"""
错题整理AI助手 - 完整优化版
功能：拍照识别、AI分析（自动生成答案）、错题本（分页）、导出错题（题目+答案分离）、导出相似题
"""

import os
os.environ['KMP_DUPLICATE_LIB_OK'] = 'TRUE'

from flask import Flask, request, jsonify, send_file
from openai import OpenAI
from dotenv import load_dotenv
import json
from datetime import datetime, timedelta
import csv
import io
import base64
from PIL import Image, ImageEnhance, ImageFilter
import re
import pytesseract
import warnings
warnings.filterwarnings('ignore')

# ========== 配置 Tesseract 路径 ==========
# ========== 配置 Tesseract 路径（云端版） ==========
import platform
import subprocess

def setup_tesseract():
    """自动检测并配置 Tesseract 路径，兼容本地和云端"""
    system = platform.system()
    
    if system == 'Windows':
        # 本地 Windows 环境
        possible_paths = [
            r'C:\Program Files\Tesseract-OCR\tesseract.exe',
            r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe',
            r'D:\Tesseract-OCR\tesseract.exe',
        ]
        for path in possible_paths:
            if os.path.exists(path):
                pytesseract.pytesseract.tesseract_cmd = path
                print(f"✅ 找到 Tesseract: {path}")
                return True
        print("⚠️ 未找到 Tesseract，OCR 功能将不可用")
        return False
    else:
        # Linux/云端环境（Railway、Render 等）
        try:
            # 检查 tesseract 是否在 PATH 中
            result = subprocess.run(['tesseract', '--version'], 
                                   capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                print("✅ Tesseract 已就绪（系统 PATH）")
                return True
        except:
            pass
        print("⚠️ 未找到 Tesseract，OCR 功能可能不可用")
        return False

# 运行配置
setup_tesseract()

load_dotenv()

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

UPLOAD_FOLDER = 'uploads'
EXPORT_FOLDER = 'exports'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(EXPORT_FOLDER, exist_ok=True)

# ========== 年级和科目配置 ==========
GRADES = ['一年级', '二年级', '三年级', '四年级', '五年级', '六年级', '初一', '初二', '初三', '高一', '高二', '高三']
SUBJECTS = ['数学', '语文', '英语', '物理', '化学', '生物', '历史', '地理', '政治']

# ========== 检查 Tesseract 状态 ==========
try:
    version = pytesseract.get_tesseract_version()
    langs = pytesseract.get_languages()
    print(f"✅ Tesseract OCR 已就绪 (版本: {version})")
    print(f"✅ 可用语言: {langs}")
    if 'chi_sim' not in langs:
        print("⚠️ 警告：未安装简体中文语言包")
except Exception as e:
    print(f"⚠️ Tesseract OCR 未配置: {e}")

# ========== 初始化 AI 客户端 ==========
api_key = os.getenv("DEEPSEEK_API_KEY")
if api_key:
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")
    print("✅ AI客户端已配置")
else:
    client = None
    print("⚠️ 未配置API密钥，AI功能不可用")

# ========== 数据存储 ==========
QUESTIONS_FILE = 'wrong_questions.json'

def load_questions():
    if os.path.exists(QUESTIONS_FILE):
        with open(QUESTIONS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []

def save_questions(questions):
    with open(QUESTIONS_FILE, 'w', encoding='utf-8') as f:
        json.dump(questions, f, ensure_ascii=False, indent=2)

# ========== OCR 识别函数 ==========
def ocr_image(image_data):
    try:
        if ',' in image_data:
            image_data = image_data.split(',')[1]
        image_bytes = base64.b64decode(image_data)
        image = Image.open(io.BytesIO(image_bytes))
        
        if image.mode != 'RGB':
            image = image.convert('RGB')
        gray = image.convert('L')
        enhancer = ImageEnhance.Contrast(gray)
        enhanced = enhancer.enhance(2.5)
        threshold = 180
        binary = enhanced.point(lambda p: 255 if p > threshold else 0)
        binary = binary.filter(ImageFilter.SHARPEN)
        
        width, height = binary.size
        if width < 1200:
            binary = binary.resize((width * 2, height * 2), Image.LANCZOS)
        
        text = pytesseract.image_to_string(binary, lang='chi_sim+eng')
        text = text.strip()
        text = re.sub(r'\n+', '\n', text)
        text = re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9\s\.\,\!\?\-\+\*\=\/\(\)\[\]\{\}\<\>\:\;\"\'\\|`~@#$%^&_]', '', text)
        
        return text if text else None
    except Exception as e:
        print(f"OCR识别失败: {e}")
        return None

# ========== AI 分析函数 ==========
def analyze_question(question, subject, grade):
    """分析错题并生成正确答案"""
    if not client:
        return {
            "error_type": "API未配置",
            "error_reason": "请配置DEEPSEEK_API_KEY",
            "knowledge_points": ["需要配置API"],
            "suggestions": "在.env文件中设置API密钥",
            "difficulty": "中等",
            "correct_answer": "请配置API密钥"
        }
    
    prompt = f"""分析错题并给出正确答案：
年级：{grade}
科目：{subject}
题目：{question}

请分析：
1. 这道题可能出现的错误类型和原因
2. 涉及的知识点
3. 学习建议
4. 正确答案

输出JSON：
{{"error_type":"概念不清/计算错误/审题失误/思路偏差",
"error_reason":"错误原因分析",
"knowledge_points":["知识点1","知识点2"],
"suggestions":"学习建议",
"difficulty":"简单/中等/困难",
"correct_answer":"正确答案"}}"""
    
    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=600
        )
        result = response.choices[0].message.content
        if '```json' in result:
            result = result.split('```json')[1].split('```')[0]
        return json.loads(result)
    except Exception as e:
        return {
            "error_type": "分析失败", 
            "error_reason": str(e), 
            "knowledge_points": [], 
            "suggestions": "重试", 
            "difficulty": "中等",
            "correct_answer": "分析失败"
        }

def generate_similar(question, subject, grade, knowledge_points):
    """生成相似题（只生成题目，不含解题思路）"""
    if not client:
        return {"question": "请配置API", "answer": ""}
    
    prompt = f"""基于题目生成一道相似的练习题：
年级：{grade}
科目：{subject}
原题：{question}
知识点：{knowledge_points}

输出JSON：
{{"question":"新题目","answer":"标准答案"}}"""
    
    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=500
        )
        result = response.choices[0].message.content
        if '```json' in result:
            result = result.split('```json')[1].split('```')[0]
        return json.loads(result)
    except:
        return {"question": "生成失败", "answer": ""}

def regenerate_similar(question_id):
    """重新生成某道错题的相似题"""
    questions = load_questions()
    for q in questions:
        if q.get('id') == question_id:
            new_similar = generate_similar(
                q.get('question', ''),
                q.get('subject', ''),
                q.get('grade', ''),
                q.get('knowledge_points', [])
            )
            return new_similar
    return None

def regenerate_all_similar():
    """为所有错题重新生成相似题"""
    questions = load_questions()
    count = 0
    for q in questions:
        generate_similar(
            q.get('question', ''),
            q.get('subject', ''),
            q.get('grade', ''),
            q.get('knowledge_points', [])
        )
        count += 1
    return count

# ========== 导出功能 ==========
def export_to_csv(questions, filename):
    """导出错题 - 题目在前，答案在最后"""
    output = io.StringIO()
    writer = csv.writer(output)
    
    writer.writerow(['=' * 40])
    writer.writerow(['错题本导出 - 题目部分'])
    writer.writerow(['=' * 40])
    writer.writerow(['序号', '年级', '科目', '题目', '错误类型', '错误原因', '日期'])
    
    for idx, q in enumerate(questions, 1):
        writer.writerow([
            idx, q.get('grade', ''), q.get('subject', ''),
            q.get('question', ''), q.get('error_type', ''),
            q.get('error_reason', ''), q.get('date', '')
        ])
    
    writer.writerow([])
    writer.writerow(['=' * 40])
    writer.writerow(['错题本导出 - 参考答案'])
    writer.writerow(['=' * 40])
    writer.writerow(['序号', '年级', '科目', '正确答案'])
    
    for idx, q in enumerate(questions, 1):
        writer.writerow([
            idx, q.get('grade', ''), q.get('subject', ''),
            q.get('correct_answer', '')
        ])
    
    with open(filename, 'w', encoding='utf-8-sig') as f:
        f.write(output.getvalue())
    return filename

def export_similar_questions_filtered(questions, filename):
    """导出相似题 - 只导出练习题，答案放最后"""
    similar_list = []
    for q in questions:
        similar = generate_similar(
            q.get('question', ''), q.get('subject', ''),
            q.get('grade', ''), q.get('knowledge_points', [])
        )
        similar_list.append({
            'grade': q.get('grade', ''),
            'subject': q.get('subject', ''),
            'question': similar.get('question', ''),
            'answer': similar.get('answer', '')
        })
    
    with open(filename, 'w', encoding='utf-8') as f:
        f.write("=" * 60 + "\n")
        f.write("相似练习题导出\n")
        f.write(f"导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("=" * 60 + "\n\n")
        
        f.write("【第一部分：练习题】\n")
        f.write("-" * 40 + "\n\n")
        
        for idx, item in enumerate(similar_list, 1):
            f.write(f"第{idx}题\n")
            f.write(f"年级：{item['grade']}\n")
            f.write(f"科目：{item['subject']}\n")
            f.write(f"题目：{item['question']}\n")
            f.write("-" * 30 + "\n\n")
        
        f.write("\n" + "=" * 60 + "\n")
        f.write("【第二部分：参考答案】\n")
        f.write("-" * 40 + "\n\n")
        
        for idx, item in enumerate(similar_list, 1):
            f.write(f"第{idx}题答案：{item['answer']}\n")
            f.write("-" * 30 + "\n")
    
    return filename

def filter_questions(questions, grade, subject, time_range):
    """通用筛选函数"""
    if grade != 'all':
        questions = [q for q in questions if q.get('grade') == grade]
    if subject != 'all':
        questions = [q for q in questions if q.get('subject') == subject]
    if time_range != 'all':
        now = datetime.now()
        if time_range == 'today':
            start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif time_range == 'week':
            start_date = now - timedelta(days=now.weekday())
            start_date = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
        elif time_range == 'month':
            start_date = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        elif time_range == 'last7':
            start_date = now - timedelta(days=7)
        elif time_range == 'last30':
            start_date = now - timedelta(days=30)
        else:
            start_date = None
        
        if start_date:
            filtered = []
            for q in questions:
                try:
                    q_date = datetime.strptime(q.get('date', ''), '%Y-%m-%d %H:%M')
                    if q_date >= start_date:
                        filtered.append(q)
                except:
                    pass
            questions = filtered
    return questions
# ========== HTML 页面 ==========
HTML = '''
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>错题整理AI助手</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: system-ui, sans-serif; background: linear-gradient(135deg, #667eea, #764ba2); min-height: 100vh; padding: 20px; }
        .container { max-width: 900px; margin: 0 auto; }
        .header { text-align: center; color: white; margin-bottom: 20px; }
        .tabs { display: flex; gap: 10px; margin-bottom: 20px; flex-wrap: wrap; }
        .tab { background: rgba(255,255,255,0.2); padding: 10px 20px; border-radius: 30px; color: white; cursor: pointer; }
        .tab.active { background: white; color: #667eea; }
        .card { background: white; border-radius: 20px; padding: 20px; display: none; }
        .card.active { display: block; }
        .form-group { margin-bottom: 15px; }
        label { font-weight: 500; display: block; margin-bottom: 5px; color: #333; }
        select, textarea { width: 100%; padding: 10px; border: 1px solid #ddd; border-radius: 10px; font-size: 14px; }
        button { background: linear-gradient(135deg, #667eea, #764ba2); color: white; border: none; padding: 12px; border-radius: 25px; cursor: pointer; width: 100%; margin-bottom: 10px; }
        .btn-group { display: flex; gap: 10px; }
        .btn-group button { flex: 1; margin-bottom: 0; }
        .btn-delete { background: #dc3545; }
        .btn-export { background: #28a745; }
        .btn-regenerate { background: #17a2b8; padding: 4px 10px; font-size: 12px; width: auto; margin: 0; }
        
        .question-item { background: #f8f9fa; border-radius: 12px; padding: 10px 12px; margin-bottom: 8px; }
        .question-row { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
        .question-info { flex: 1; cursor: pointer; }
        .question-title { font-size: 14px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 350px; }
        .question-meta { font-size: 11px; color: #888; margin-top: 4px; }
        .question-actions { display: flex; gap: 6px; flex-shrink: 0; }
        .delete-item { background: #dc3545; color: white; border: none; border-radius: 12px; padding: 4px 10px; cursor: pointer; font-size: 11px; }
        .similar-item { background: #e8f5e9; border-radius: 8px; padding: 8px; margin-top: 8px; font-size: 12px; display: none; }
        .similar-item.show { display: block; }
        .similar-question { color: #2e7d32; margin-bottom: 5px; }
        .similar-answer { color: #1565c0; font-size: 11px; }
        
        .export-filters { display: flex; gap: 8px; margin: 15px 0; flex-wrap: wrap; }
        .export-filters select { flex: 1; padding: 8px; border-radius: 8px; font-size: 13px; }
        .export-filters button { flex: 0.5; margin: 0; padding: 8px; font-size: 13px; }
        
        .pagination { display: flex; justify-content: center; gap: 8px; margin-top: 15px; flex-wrap: wrap; }
        .page-btn { background: #e0e0e0; color: #333; padding: 5px 12px; border-radius: 20px; font-size: 13px; width: auto; margin: 0; }
        .page-btn.active { background: #667eea; color: white; }
        .page-btn:hover { background: #667eea; color: white; }
        
        .stats-card { background: linear-gradient(135deg, #667eea, #764ba2); color: white; padding: 15px; border-radius: 12px; text-align: center; margin-bottom: 10px; }
        .stats-number { font-size: 28px; font-weight: bold; }
        .result-box { background: #f0f4ff; border-radius: 12px; padding: 15px; margin-top: 15px; font-size: 13px; }
        .loading { text-align: center; padding: 20px; }
        .spinner { width: 30px; height: 30px; border: 3px solid #f3f3f3; border-top: 3px solid #667eea; border-radius: 50%; animation: spin 1s linear infinite; margin: 0 auto 10px; }
        @keyframes spin { 100% { transform: rotate(360deg); } }
        .image-preview-area { border: 2px dashed #ddd; border-radius: 12px; padding: 15px; text-align: center; cursor: pointer; margin-bottom: 10px; }
        .image-preview { max-width: 100%; max-height: 150px; margin-top: 10px; }
        .ocr-result { background: #e8f5e9; padding: 10px; border-radius: 8px; margin-top: 10px; font-size: 12px; }
        .input-method { display: flex; gap: 10px; margin-bottom: 15px; }
        .method-btn { flex: 1; text-align: center; padding: 8px; background: #f0f0f0; border-radius: 20px; cursor: pointer; font-size: 14px; }
        .method-btn.active { background: #667eea; color: white; }
        .section-title { font-size: 16px; font-weight: bold; margin: 15px 0 10px 0; color: #333; border-left: 3px solid #667eea; padding-left: 10px; }
        .row2cols { display: flex; gap: 15px; }
        .row2cols .form-group { flex: 1; }
        .success-msg { background: #d4edda; color: #155724; padding: 10px; border-radius: 8px; margin-top: 10px; text-align: center; }
    </style>
</head>
<body>
<div class="container">
    <div class="header"><h1>📚 错题整理AI助手</h1><p>拍照识别 | 智能分析 | 自动生成答案</p></div>
    <div class="tabs"><div class="tab active" data-tab="input">📝 录入</div><div class="tab" data-tab="list">📋 错题本</div><div class="tab" data-tab="stats">📊 统计</div></div>
    
    <!-- 录入页面（简化版：无需输入学生答案和正确答案） -->
    <div class="card active" id="input">
        <div class="row2cols">
            <div class="form-group"><label>年级</label><select id="grade">''' + ''.join([f'<option>{g}</option>' for g in GRADES]) + '''</select></div>
            <div class="form-group"><label>科目</label><select id="subject">''' + ''.join([f'<option>{s}</option>' for s in SUBJECTS]) + '''</select></div>
        </div>
        <div class="input-method"><div class="method-btn active" data-method="text">文字输入</div><div class="method-btn" data-method="image">拍照识别</div></div>
        <div id="textMode"><div class="form-group"><label>题目</label><textarea id="question" rows="4" placeholder="请输入题目..."></textarea></div></div>
        <div id="imageMode" style="display:none;"><div class="image-preview-area" id="uploadArea"><div>📸 点击拍照或选择图片</div><input type="file" id="imageInput" accept="image/*" style="display:none;"><img id="preview" class="image-preview" style="display:none;"></div><div id="ocrResult" class="ocr-result" style="display:none;"><strong>识别结果：</strong><div id="recognizedText"></div><button id="useOcrBtn" style="margin-top:8px;padding:5px;font-size:12px;">✓ 使用识别结果</button></div></div>
        <button id="submitBtn">🤖 AI分析并生成答案</button>
        <div id="result" class="result-box" style="display:none;"></div>
    </div>
    
    <!-- 错题本页面 -->
    <div class="card" id="list">
        <div class="btn-group"><button id="refreshList">🔄 刷新</button><button id="regenerateAllBtn" class="btn-export">🔄 重新生成所有相似题</button></div>
        <div id="questionList" style="margin-top: 15px;"></div>
        <div id="pagination" class="pagination"></div>
        
        <div class="section-title">📥 导出错题</div>
        <div class="export-filters">
            <select id="exportGrade"><option value="all">全部年级</option>''' + ''.join([f'<option>{g}</option>' for g in GRADES]) + '''</select>
            <select id="exportSubject"><option value="all">全部科目</option>''' + ''.join([f'<option>{s}</option>' for s in SUBJECTS]) + '''</select>
            <select id="exportTime"><option value="all">全部时间</option><option value="today">今天</option><option value="week">本周</option><option value="month">本月</option><option value="last7">最近7天</option><option value="last30">最近30天</option></select>
            <button id="exportFilteredBtn" class="btn-export">📥 按条件导出错题</button>
        </div>
        
        <div class="section-title">📥 导出相似题</div>
        <div class="export-filters">
            <select id="similarGrade"><option value="all">全部年级</option>''' + ''.join([f'<option>{g}</option>' for g in GRADES]) + '''</select>
            <select id="similarSubject"><option value="all">全部科目</option>''' + ''.join([f'<option>{s}</option>' for s in SUBJECTS]) + '''</select>
            <select id="similarTime"><option value="all">全部时间</option><option value="today">今天</option><option value="week">本周</option><option value="month">本月</option><option value="last7">最近7天</option><option value="last30">最近30天</option></select>
            <button id="exportSimilarFilteredBtn" class="btn-export">📥 按条件导出相似题</button>
        </div>
        
        <div class="btn-group" style="margin-top: 10px;"><button id="exportCsvBtn" class="btn-export">📥 导出全部错题</button><button id="exportSimilarBtn" class="btn-export">📥 导出全部相似题</button></div>
        <div id="exportMsg" style="display:none;" class="success-msg"></div>
    </div>
    
    <!-- 统计页面 -->
    <div class="card" id="stats"><button id="refreshStats">🔄 刷新</button><div id="statsContent"></div></div>
</div>

<script>
let currentMethod = 'text', currentImageBase64 = null, currentOcrText = '';
let allQuestions = [];
let currentPage = 1;
const pageSize = 10;

document.querySelectorAll('.method-btn').forEach(btn => { btn.addEventListener('click', () => { document.querySelectorAll('.method-btn').forEach(b => b.classList.remove('active')); btn.classList.add('active'); currentMethod = btn.dataset.method; document.getElementById('textMode').style.display = currentMethod === 'text' ? 'block' : 'none'; document.getElementById('imageMode').style.display = currentMethod === 'image' ? 'block' : 'none'; }); });
const uploadArea = document.getElementById('uploadArea'), imageInput = document.getElementById('imageInput'), preview = document.getElementById('preview'), ocrResultDiv = document.getElementById('ocrResult'), recognizedTextSpan = document.getElementById('recognizedText');
uploadArea.onclick = () => imageInput.click();
imageInput.onchange = (e) => { if (e.target.files.length > 0) processImage(e.target.files[0]); };
async function processImage(file) { const reader = new FileReader(); reader.onload = async (e) => { preview.src = e.target.result; preview.style.display = 'block'; currentImageBase64 = e.target.result; ocrResultDiv.style.display = 'block'; recognizedTextSpan.innerHTML = '识别中...'; try { const res = await fetch('/ocr', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({image: currentImageBase64}) }); const data = await res.json(); if (data.text && data.text.trim()) { currentOcrText = data.text; recognizedTextSpan.innerHTML = currentOcrText.substring(0, 200); } else { recognizedTextSpan.innerHTML = '未识别到文字'; } } catch(err) { recognizedTextSpan.innerHTML = '识别失败'; } }; reader.readAsDataURL(file); }
document.getElementById('useOcrBtn').onclick = () => { if (currentOcrText) { document.getElementById('question').value = currentOcrText; alert('已填入题目框'); } };
document.querySelectorAll('.tab').forEach(tab => { tab.addEventListener('click', () => { const tabId = tab.dataset.tab; document.querySelectorAll('.tab').forEach(t => t.classList.remove('active')); tab.classList.add('active'); document.querySelectorAll('.card').forEach(c => c.classList.remove('active')); document.getElementById(tabId).classList.add('active'); if (tabId === 'list') { loadQuestions(); loadStats(); } if (tabId === 'stats') loadStats(); }); });
document.getElementById('submitBtn').onclick = async () => { const grade = document.getElementById('grade').value; const subject = document.getElementById('subject').value; let question = document.getElementById('question').value; if (currentMethod === 'image' && !question && currentOcrText) question = currentOcrText; if (!question) { alert('请填写题目'); return; } const resultDiv = document.getElementById('result'); resultDiv.style.display = 'block'; resultDiv.innerHTML = '<div class="loading"><div class="spinner"></div>AI分析中...</div>'; try { const res = await fetch('/analyze', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({grade, subject, question}) }); const data = await res.json(); if (res.ok) { resultDiv.innerHTML = '<strong>🔍 分析结果</strong><br>📌 错误类型：' + data.analysis.error_type + '<br>📖 错误原因：' + data.analysis.error_reason + '<br>📚 知识点：' + data.analysis.knowledge_points.join('、') + '<br>💡 建议：' + data.analysis.suggestions + '<br>⭐ 难度：' + data.analysis.difficulty + '<hr><strong>✅ 正确答案</strong><br>' + data.analysis.correct_answer + '<hr><strong>📝 相似题</strong><br>📌 题目：' + data.similar.question + '<br>🔑 答案：' + data.similar.answer; document.getElementById('question').value = ''; preview.style.display = 'none'; ocrResultDiv.style.display = 'none'; currentOcrText = ''; loadQuestions(); loadStats(); } else { resultDiv.innerHTML = '分析失败：' + data.error; } } catch(err) { resultDiv.innerHTML = '请求失败：' + err.message; } };

async function loadQuestions() { const res = await fetch('/questions'); allQuestions = await res.json(); renderQuestions(); }
function renderQuestions() { const totalPages = Math.ceil(allQuestions.length / pageSize); const start = (currentPage - 1) * pageSize; const pageQuestions = allQuestions.slice(start, start + pageSize); const container = document.getElementById('questionList'); if (allQuestions.length === 0) { container.innerHTML = '<div style="text-align:center;color:#888;padding:20px;">暂无错题</div>'; document.getElementById('pagination').innerHTML = ''; return; }
container.innerHTML = pageQuestions.map(q => `<div class="question-item" data-id="${q.id}"><div class="question-row"><div class="question-info" onclick="showDetail(${q.id})"><div class="question-title"><strong>${q.grade || '未分级'} ${q.subject}</strong> | ${q.question.substring(0, 40)}${q.question.length > 40 ? '...' : ''}</div><div class="question-meta">${q.error_type} | ${q.date}</div></div><div class="question-actions"><button class="btn-regenerate" onclick="regenerateSimilar(${q.id}, event)">🔄 重生成相似题</button><button class="delete-item" onclick="deleteQuestion(${q.id}, event)">删除</button></div></div><div id="similar-${q.id}" class="similar-item"></div></div>`).join('');
let pagesHtml = ''; for (let i = 1; i <= totalPages; i++) { pagesHtml += `<button class="page-btn ${i === currentPage ? 'active' : ''}" onclick="goToPage(${i})">${i}</button>`; } document.getElementById('pagination').innerHTML = pagesHtml; }
function goToPage(page) { currentPage = page; renderQuestions(); }
window.regenerateSimilar = async (id, event) => { event.stopPropagation(); const similarDiv = document.getElementById(`similar-${id}`); similarDiv.innerHTML = '<div class="spinner" style="width:20px;height:20px;"></div> 生成中...'; similarDiv.classList.add('show'); try { const res = await fetch('/regenerate_similar/' + id); const data = await res.json(); if (res.ok) { similarDiv.innerHTML = `<div class="similar-question"><strong>📝 新相似题：</strong> ${data.question}</div><div class="similar-answer"><strong>🔑 答案：</strong> ${data.answer}</div>`; } else { similarDiv.innerHTML = '<div style="color:red;">生成失败</div>'; } } catch(err) { similarDiv.innerHTML = '<div style="color:red;">生成失败</div>'; } };
window.deleteQuestion = async (id, event) => { event.stopPropagation(); if (confirm('确定删除？')) { const res = await fetch('/question/' + id, {method: 'DELETE'}); if (res.ok) { loadQuestions(); loadStats(); alert('删除成功'); } } };
window.showDetail = async (id) => { const res = await fetch('/question/' + id); const q = await res.json(); alert('题目：' + q.question + '\\n\\n正确答案：' + q.correct_answer + '\\n\\n错误类型：' + q.error_type + '\\n\\n错误原因：' + q.error_reason + '\\n\\n建议：' + q.suggestions); };
async function loadStats() { const res = await fetch('/stats'); const stats = await res.json(); const container = document.getElementById('statsContent'); if (stats.total === 0) { container.innerHTML = '<div style="text-align:center;color:#888;padding:20px;">暂无数据</div>'; return; } container.innerHTML = '<div class="stats-card"><div class="stats-number">' + stats.total + '</div><div>总错题数</div></div><div class="result-box"><strong>📚 按年级</strong><br>' + Object.entries(stats.by_grade).map(([k,v]) => k + ': ' + v + '道').join('<br>') + '</div><div class="result-box"><strong>📚 按科目</strong><br>' + Object.entries(stats.by_subject).map(([k,v]) => k + ': ' + v + '道').join('<br>') + '</div><div class="result-box"><strong>⚠️ 按错误类型</strong><br>' + Object.entries(stats.by_error_type).map(([k,v]) => k + ': ' + v + '道').join('<br>') + '</div>'; }
async function exportData(type) { const msgDiv = document.getElementById('exportMsg'); msgDiv.style.display = 'block'; msgDiv.innerHTML = '<div class="spinner"></div>导出中...'; try { const res = await fetch('/export/' + type); if (res.ok) { const blob = await res.blob(); const url = window.URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'export.' + (type === 'csv' ? 'csv' : 'txt'); a.click(); URL.revokeObjectURL(url); msgDiv.innerHTML = '✅ 导出成功！'; } else { msgDiv.innerHTML = '导出失败'; } } catch(err) { msgDiv.innerHTML = '导出失败'; } setTimeout(() => { msgDiv.style.display = 'none'; }, 2000); }
document.getElementById('exportCsvBtn').onclick = () => exportData('csv');
document.getElementById('exportSimilarBtn').onclick = () => exportData('similar');
document.getElementById('refreshList').onclick = () => { loadQuestions(); loadStats(); };
document.getElementById('refreshStats').onclick = loadStats;
document.getElementById('regenerateAllBtn').onclick = async () => { if (confirm('确定要为所有错题重新生成相似题吗？')) { const msgDiv = document.getElementById('exportMsg'); msgDiv.style.display = 'block'; msgDiv.innerHTML = '<div class="spinner"></div>批量生成中...'; try { const res = await fetch('/regenerate_all_similar', {method: 'POST'}); const data = await res.json(); if (res.ok) { msgDiv.innerHTML = '✅ 已为 ' + data.count + ' 道错题重新生成相似题！'; loadQuestions(); } else { msgDiv.innerHTML = '❌ 生成失败：' + data.error; } } catch(err) { msgDiv.innerHTML = '❌ 生成失败：' + err.message; } setTimeout(() => { msgDiv.style.display = 'none'; }, 3000); } };
document.getElementById('exportFilteredBtn').onclick = async () => { const grade = document.getElementById('exportGrade').value; const subject = document.getElementById('exportSubject').value; const timeRange = document.getElementById('exportTime').value; const msgDiv = document.getElementById('exportMsg'); msgDiv.style.display = 'block'; msgDiv.innerHTML = '<div class="spinner"></div>导出中...'; try { const res = await fetch(`/export_filtered_csv?grade=${grade}&subject=${subject}&time=${timeRange}`); if (res.ok) { const blob = await res.blob(); const url = window.URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'wrong_questions_filtered.csv'; a.click(); URL.revokeObjectURL(url); msgDiv.innerHTML = '✅ 导出成功！'; } else { msgDiv.innerHTML = '导出失败'; } } catch(err) { msgDiv.innerHTML = '导出失败'; } setTimeout(() => { msgDiv.style.display = 'none'; }, 2000); };
document.getElementById('exportSimilarFilteredBtn').onclick = async () => { const grade = document.getElementById('similarGrade').value; const subject = document.getElementById('similarSubject').value; const timeRange = document.getElementById('similarTime').value; const msgDiv = document.getElementById('exportMsg'); msgDiv.style.display = 'block'; msgDiv.innerHTML = '<div class="spinner"></div>导出中...'; try { const res = await fetch(`/export_filtered_similar?grade=${grade}&subject=${subject}&time=${timeRange}`); if (res.ok) { const blob = await res.blob(); const url = window.URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'similar_questions_filtered.txt'; a.click(); URL.revokeObjectURL(url); msgDiv.innerHTML = '✅ 导出成功！'; } else { msgDiv.innerHTML = '导出失败'; } } catch(err) { msgDiv.innerHTML = '导出失败'; } setTimeout(() => { msgDiv.style.display = 'none'; }, 2000); };
loadQuestions();
</script>
</body>
</html>
'''
# ========== Flask 路由 ==========
@app.route('/')
def index():
    return HTML

@app.route('/ocr', methods=['POST'])
def ocr():
    image_data = request.json.get('image', '')
    if not image_data:
        return jsonify({'error': '没有图片'}), 400
    text = ocr_image(image_data)
    return jsonify({'text': text or ''})

@app.route('/analyze', methods=['POST'])
def analyze():
    data = request.json
    grade = data.get('grade')
    subject = data.get('subject')
    question = data.get('question')
    
    analysis = analyze_question(question, subject, grade)
    similar = generate_similar(question, subject, grade, analysis.get('knowledge_points', []))
    
    questions = load_questions()
    new_id = max([q.get('id', 0) for q in questions], default=0) + 1
    questions.append({
        'id': new_id, 'grade': grade, 'subject': subject, 'question': question,
        'correct_answer': analysis.get('correct_answer', ''),
        'error_type': analysis.get('error_type', ''),
        'error_reason': analysis.get('error_reason', ''),
        'knowledge_points': analysis.get('knowledge_points', []),
        'suggestions': analysis.get('suggestions', ''),
        'difficulty': analysis.get('difficulty', '中等'),
        'date': datetime.now().strftime('%Y-%m-%d %H:%M')
    })
    save_questions(questions)
    return jsonify({'analysis': analysis, 'similar': similar})

@app.route('/regenerate_similar/<int:qid>', methods=['GET'])
def regenerate_similar_route(qid):
    new_similar = regenerate_similar(qid)
    if new_similar:
        return jsonify(new_similar)
    return jsonify({'error': '生成失败'}), 500

@app.route('/regenerate_all_similar', methods=['POST'])
def regenerate_all_similar_route():
    count = regenerate_all_similar()
    return jsonify({'success': True, 'count': count})

@app.route('/questions', methods=['GET'])
def get_questions():
    return jsonify(load_questions())

@app.route('/question/<int:qid>', methods=['GET'])
def get_question(qid):
    for q in load_questions():
        if q['id'] == qid:
            return jsonify(q)
    return jsonify({'error': '未找到'}), 404

@app.route('/question/<int:qid>', methods=['DELETE'])
def delete_question(qid):
    questions = load_questions()
    new_questions = [q for q in questions if q.get('id') != qid]
    save_questions(new_questions)
    return jsonify({'success': True})

@app.route('/delete_all', methods=['DELETE'])
def delete_all():
    save_questions([])
    return jsonify({'success': True})

@app.route('/stats', methods=['GET'])
def get_stats():
    questions = load_questions()
    by_grade, by_subject, by_error_type = {}, {}, {}
    for q in questions:
        grade = q.get('grade', '未分级')
        subject = q.get('subject', '其他')
        error_type = q.get('error_type', '其他')
        by_grade[grade] = by_grade.get(grade, 0) + 1
        by_subject[subject] = by_subject.get(subject, 0) + 1
        by_error_type[error_type] = by_error_type.get(error_type, 0) + 1
    return jsonify({'total': len(questions), 'by_grade': by_grade, 'by_subject': by_subject, 'by_error_type': by_error_type})

@app.route('/export/<export_type>', methods=['GET'])
def export_data(export_type):
    questions = load_questions()
    if not questions:
        return jsonify({'error': '没有可导出的数据'}), 404
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    if export_type == 'csv':
        filename = os.path.join(EXPORT_FOLDER, f'wrong_questions_{timestamp}.csv')
        export_to_csv(questions, filename)
        return send_file(filename, as_attachment=True, download_name=f'错题本_{timestamp}.csv')
    elif export_type == 'similar':
        filename = os.path.join(EXPORT_FOLDER, f'similar_questions_{timestamp}.txt')
        export_similar_questions_filtered(questions, filename)
        return send_file(filename, as_attachment=True, download_name=f'相似练习题_{timestamp}.txt')
    else:
        return jsonify({'error': '不支持的导出格式'}), 400

@app.route('/export_filtered_csv', methods=['GET'])
def export_filtered_csv():
    grade = request.args.get('grade', 'all')
    subject = request.args.get('subject', 'all')
    time_range = request.args.get('time', 'all')
    
    questions = load_questions()
    questions = filter_questions(questions, grade, subject, time_range)
    
    if not questions:
        return jsonify({'error': '没有符合条件的数据'}), 404
    
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    grade_name = grade if grade != 'all' else '全部'
    subject_name = subject if subject != 'all' else '全部'
    time_name = {
        'today': '今天', 'week': '本周', 'month': '本月', 
        'last7': '最近7天', 'last30': '最近30天', 'all': '全部'
    }.get(time_range, time_range)
    
    filename = os.path.join(EXPORT_FOLDER, f'wrong_questions_{grade_name}_{subject_name}_{time_name}_{timestamp}.csv')
    export_to_csv(questions, filename)
    return send_file(filename, as_attachment=True, download_name=f'错题本_{grade_name}_{subject_name}_{time_name}_{timestamp}.csv')

@app.route('/export_filtered_similar', methods=['GET'])
def export_filtered_similar():
    grade = request.args.get('grade', 'all')
    subject = request.args.get('subject', 'all')
    time_range = request.args.get('time', 'all')
    
    questions = load_questions()
    questions = filter_questions(questions, grade, subject, time_range)
    
    if not questions:
        return jsonify({'error': '没有符合条件的数据'}), 404
    
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    grade_name = grade if grade != 'all' else '全部'
    subject_name = subject if subject != 'all' else '全部'
    time_name = {
        'today': '今天', 'week': '本周', 'month': '本月', 
        'last7': '最近7天', 'last30': '最近30天', 'all': '全部'
    }.get(time_range, time_range)
    
    filename = os.path.join(EXPORT_FOLDER, f'similar_questions_{grade_name}_{subject_name}_{time_name}_{timestamp}.txt')
    export_similar_questions_filtered(questions, filename)
    return send_file(filename, as_attachment=True, download_name=f'相似练习题_{grade_name}_{subject_name}_{time_name}_{timestamp}.txt')

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print("=" * 50)
    print("📚 错题整理AI助手 - 简化录入版")
    print("=" * 50)
    print(f"服务启动，端口: {port}")
    print(f"Tesseract: 已配置")
    print(f"AI客户端: {'已配置' if client else '未配置'}")
    print("=" * 50)
    print(f"访问地址: http://127.0.0.1:{port}")
    print("=" * 50)
    app.run(debug=False, host='0.0.0.0', port=port)