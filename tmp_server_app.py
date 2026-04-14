from flask import Flask, request, jsonify, send_from_directory, redirect, url_for
from pathlib import Path
from datetime import datetime
import json
import uuid

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
DATA_DIR = BASE_DIR / "data"

UPLOAD_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)

TASK_FILE = DATA_DIR / "tasks.json"


# ================= 数据读写 =================

def load_tasks():
    if not TASK_FILE.exists():
        return []
    try:
        return json.loads(TASK_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_tasks(tasks):
    TASK_FILE.write_text(
        json.dumps(tasks, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


# ================= API =================

@app.route("/api/tasks/update", methods=["POST"])
def update_task():
    data = request.get_json(force=True)
    task_id = data.get("id")
    status = data.get("status")
    result = data.get("result", "")

    tasks = load_tasks()
    updated = False

    for task in tasks:
        if task.get("id") == task_id:
            task["status"] = status
            task["result"] = result
            task["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            updated = True
            break

    save_tasks(tasks)

    if not updated:
        return jsonify({"ok": False, "error": "task not found"}), 404

    return jsonify({"ok": True})


@app.route("/api/tasks/create", methods=["POST"])
def create_task():
    sender = request.form.get("sender", "")
    uploaded_files = request.files.getlist("images")

    if not uploaded_files:
        return jsonify({"ok": False, "error": "missing images"}), 400

    tasks = load_tasks()
    created_tasks = []

    for uploaded_file in uploaded_files:
        if not uploaded_file.filename:
            continue

        task_id = int(datetime.now().timestamp() * 1000000) + len(created_tasks)
        ext = Path(uploaded_file.filename).suffix or ".jpg"
        filename = f"{uuid.uuid4().hex}{ext}"
        save_path = UPLOAD_DIR / filename
        uploaded_file.save(save_path)

        image_url = f"{request.host_url.rstrip('/')}/uploads/{filename}"

        task = {
            "id": task_id,
            "image_url": image_url,
            "sender": sender,
            "status": "pending",
            "result": "",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        tasks.append(task)
        created_tasks.append(task)

    save_tasks(tasks)

    # 上传后跳转到任务列表
    return redirect(url_for('task_list_page'))


@app.route("/api/tasks", methods=["GET"])
def list_tasks():
    tasks = load_tasks()
    tasks.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return jsonify(tasks)


@app.route("/api/tasks/pending", methods=["GET"])
def pending_tasks():
    tasks = load_tasks()
    pending = [task for task in tasks if task.get("status") == "pending"]
    pending.sort(key=lambda item: item.get("created_at", ""))
    return jsonify(pending)


# ================= 页面 =================

@app.route("/")
def home():
    return """
    <!doctype html>
    <html lang="zh-CN">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>LATTE 任务管理</title>
        <style>
            :root {
                --bg: #f6f1ee;
                --card: #fffaf7;
                --text: #2f2623;
                --brand: #b88972;
                --brand-deep: #8f6757;
            }
            * { box-sizing: border-box; margin: 0; padding: 0; }
            body {
                font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
                background: var(--bg);
                color: var(--text);
                min-height: 100vh;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: 20px;
            }
            .container {
                max-width: 500px;
                width: 100%;
                background: var(--card);
                border-radius: 24px;
                padding: 48px 40px;
                box-shadow: 0 16px 40px rgba(80,55,45,.08);
                text-align: center;
            }
            h1 {
                font-size: 32px;
                margin-bottom: 12px;
                color: var(--brand-deep);
            }
            p {
                color: #6f625b;
                margin-bottom: 32px;
                font-size: 15px;
            }
            .links {
                display: flex;
                flex-direction: column;
                gap: 12px;
            }
            a {
                display: block;
                padding: 16px 24px;
                background: var(--brand);
                color: #fff;
                text-decoration: none;
                border-radius: 12px;
                font-size: 16px;
                font-weight: 500;
                transition: all 0.2s;
            }
            a:hover {
                background: var(--brand-deep);
                transform: translateY(-2px);
            }
        </style>
    </head>
    <body>
        <div class="container">
            <h1>LATTE 任务管理</h1>
            <p>上传截图任务或查看处理进度</p>
            <div class="links">
                <a href="/upload">📤 上传截图任务</a>
                <a href="/tasks">📋 查看任务列表</a>
                <a href="http://lattehncs.xyz/staff-resources.html" style="background:var(--soft);color:var(--brand-deep);border:2px solid var(--line);">← 返回员工主页</a>
            </div>
        </div>
    </body>
    </html>
    """


@app.route("/upload", methods=["GET"])
def upload_page():
    return """
    <!doctype html>
    <html lang="zh-CN">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>上传截图任务 | LATTE</title>
        <style>
            :root {
                --bg: #f6f1ee;
                --card: #fffaf7;
                --text: #2f2623;
                --muted: #6f625b;
                --brand: #b88972;
                --brand-deep: #8f6757;
                --line: #e9d8cf;
                --soft: #f3e7e1;
            }
            * { box-sizing: border-box; margin: 0; padding: 0; }
            body {
                font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
                background: var(--bg);
                color: var(--text);
                min-height: 100vh;
                padding: 20px;
            }
            .container {
                max-width: 700px;
                margin: 40px auto;
            }
            .header {
                text-align: center;
                margin-bottom: 32px;
            }
            h1 {
                font-size: 32px;
                margin-bottom: 8px;
                color: var(--brand-deep);
            }
            .subtitle {
                color: var(--muted);
                font-size: 15px;
            }
            .card {
                background: var(--card);
                border-radius: 24px;
                padding: 40px;
                box-shadow: 0 16px 40px rgba(80,55,45,.08);
            }
            label {
                display: block;
                font-weight: 600;
                margin-bottom: 8px;
                font-size: 14px;
                color: var(--text);
            }
            input[type="text"] {
                width: 100%;
                padding: 14px 16px;
                border: 2px solid var(--line);
                border-radius: 12px;
                font-size: 15px;
                margin-bottom: 24px;
                transition: border-color 0.2s;
                font-family: inherit;
            }
            input[type="text"]:focus {
                outline: none;
                border-color: var(--brand);
            }
            .upload-area {
                border: 2px dashed var(--line);
                border-radius: 16px;
                padding: 40px 20px;
                text-align: center;
                margin-bottom: 24px;
                background: var(--soft);
                cursor: pointer;
                transition: all 0.2s;
            }
            .upload-area:hover {
                border-color: var(--brand);
                background: #f9ede7;
            }
            .upload-area.dragover {
                border-color: var(--brand);
                background: #f9ede7;
            }
            .upload-icon {
                font-size: 48px;
                margin-bottom: 12px;
            }
            .upload-text {
                font-size: 16px;
                color: var(--text);
                margin-bottom: 8px;
            }
            .upload-hint {
                font-size: 13px;
                color: var(--muted);
            }
            input[type="file"] {
                display: none;
            }
            .preview-area {
                display: none;
                margin-bottom: 24px;
            }
            .preview-area.active {
                display: block;
            }
            .preview-grid {
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
                gap: 12px;
                margin-bottom: 16px;
            }
            .preview-item {
                position: relative;
                aspect-ratio: 1;
                border-radius: 12px;
                overflow: hidden;
                background: var(--soft);
            }
            .preview-item img {
                width: 100%;
                height: 100%;
                object-fit: cover;
            }
            .preview-item .remove {
                position: absolute;
                top: 6px;
                right: 6px;
                width: 24px;
                height: 24px;
                border-radius: 50%;
                background: rgba(0,0,0,0.7);
                color: #fff;
                border: none;
                cursor: pointer;
                font-size: 16px;
                line-height: 1;
                display: flex;
                align-items: center;
                justify-content: center;
            }
            .file-count {
                font-size: 14px;
                color: var(--muted);
                text-align: center;
            }
            .buttons {
                display: flex;
                gap: 12px;
            }
            button {
                flex: 1;
                padding: 16px 24px;
                border: none;
                border-radius: 12px;
                font-size: 16px;
                font-weight: 600;
                cursor: pointer;
                transition: all 0.2s;
                font-family: inherit;
            }
            .btn-primary {
                background: var(--brand);
                color: #fff;
            }
            .btn-primary:hover:not(:disabled) {
                background: var(--brand-deep);
                transform: translateY(-2px);
            }
            .btn-primary:disabled {
                opacity: 0.5;
                cursor: not-allowed;
            }
            .btn-secondary {
                background: var(--soft);
                color: var(--text);
            }
            .btn-secondary:hover {
                background: var(--line);
            }
            .back-link {
                display: inline-block;
                margin-top: 24px;
                color: var(--brand);
                text-decoration: none;
                font-size: 14px;
            }
            .back-link:hover {
                text-decoration: underline;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>📤 上传截图任务</h1>
                <p class="subtitle">支持批量上传多张截图</p>
            </div>

            <div class="card">
                <form id="uploadForm" action="/api/tasks/create" method="post" enctype="multipart/form-data">
                    <label for="sender">发送人 / 教练</label>
                    <input type="text" id="sender" name="sender" placeholder="例如：Niko" required>

                    <label>选择截图</label>
                    <div class="upload-area" id="uploadArea">
                        <div class="upload-icon">📸</div>
                        <div class="upload-text">点击选择或拖拽图片到这里</div>
                        <div class="upload-hint">支持批量上传多张图片</div>
                    </div>
                    <input type="file" id="fileInput" name="images" accept="image/*" multiple>

                    <div class="preview-area" id="previewArea">
                        <div class="preview-grid" id="previewGrid"></div>
                        <div class="file-count" id="fileCount">已选择 0 张图片</div>
                    </div>

                    <div class="buttons">
                        <button type="button" class="btn-secondary" onclick="window.location.href='/tasks'">查看任务列表</button>
                        <button type="submit" class="btn-primary" id="submitBtn" disabled>上传</button>
                    </div>
                </form>

                <a href="/" class="back-link">← 返回首页</a>
            </div>
        </div>

        <script>
            const uploadArea = document.getElementById('uploadArea');
            const fileInput = document.getElementById('fileInput');
            const previewArea = document.getElementById('previewArea');
            const previewGrid = document.getElementById('previewGrid');
            const fileCount = document.getElementById('fileCount');
            const submitBtn = document.getElementById('submitBtn');
            let selectedFiles = [];

            uploadArea.addEventListener('click', () => fileInput.click());

            fileInput.addEventListener('change', (e) => {
                handleFiles(e.target.files);
            });

            uploadArea.addEventListener('dragover', (e) => {
                e.preventDefault();
                uploadArea.classList.add('dragover');
            });

            uploadArea.addEventListener('dragleave', () => {
                uploadArea.classList.remove('dragover');
            });

            uploadArea.addEventListener('drop', (e) => {
                e.preventDefault();
                uploadArea.classList.remove('dragover');
                handleFiles(e.dataTransfer.files);
            });

            function handleFiles(files) {
                selectedFiles = Array.from(files);
                updatePreview();
            }

            function updatePreview() {
                previewGrid.innerHTML = '';

                if (selectedFiles.length === 0) {
                    previewArea.classList.remove('active');
                    submitBtn.disabled = true;
                    return;
                }

                previewArea.classList.add('active');
                submitBtn.disabled = false;
                fileCount.textContent = `已选择 ${selectedFiles.length} 张图片`;

                selectedFiles.forEach((file, index) => {
                    const reader = new FileReader();
                    reader.onload = (e) => {
                        const div = document.createElement('div');
                        div.className = 'preview-item';
                        div.innerHTML = `
                            <img src="${e.target.result}" alt="预览">
                            <button type="button" class="remove" onclick="removeFile(${index})">×</button>
                        `;
                        previewGrid.appendChild(div);
                    };
                    reader.readAsDataURL(file);
                });
            }

            function removeFile(index) {
                selectedFiles.splice(index, 1);

                const dt = new DataTransfer();
                selectedFiles.forEach(file => dt.items.add(file));
                fileInput.files = dt.files;

                updatePreview();
            }

            document.getElementById('uploadForm').addEventListener('submit', (e) => {
                submitBtn.disabled = true;
                submitBtn.textContent = '上传中...';
            });
        </script>
    </body>
    </html>
    """


@app.route("/tasks", methods=["GET"])
def task_list_page():
    tasks = load_tasks()
    tasks = sorted(tasks, key=lambda x: x.get("created_at", ""), reverse=True)

    status_colors = {
        "pending": "#f59e0b",
        "processing": "#3b82f6",
        "done": "#10b981",
        "failed": "#ef4444",
        "skipped": "#6b7280"
    }

    status_labels = {
        "pending": "等待处理",
        "processing": "处理中",
        "done": "已完成",
        "failed": "失败",
        "skipped": "已跳过"
    }

    rows = []
    for t in tasks:
        status = t.get("status", "pending")
        color = status_colors.get(status, "#6b7280")
        label = status_labels.get(status, status)

        rows.append(f"""
        <tr>
            <td class="id-cell">{t.get("id")}</td>
            <td>{t.get("sender") or "-"}</td>
            <td><a href="{t.get("image_url")}" target="_blank" class="view-link">查看图片</a></td>
            <td><span class="status-badge" style="background: {color}">{label}</span></td>
            <td class="result-cell">{t.get("result") or "-"}</td>
            <td class="time-cell">{t.get("created_at")}</td>
        </tr>
        """)

    table = "".join(rows) if rows else '<tr><td colspan="6" class="empty-cell">暂无任务</td></tr>'

    return f"""
    <!doctype html>
    <html lang="zh-CN">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>任务列表 | LATTE</title>
        <style>
            :root {{
                --bg: #f6f1ee;
                --card: #fffaf7;
                --text: #2f2623;
                --muted: #6f625b;
                --brand: #b88972;
                --brand-deep: #8f6757;
                --line: #e9d8cf;
            }}
            * {{ box-sizing: border-box; margin: 0; padding: 0; }}
            body {{
                font-family: "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
                background: var(--bg);
                color: var(--text);
                min-height: 100vh;
                padding: 20px;
            }}
            .container {{
                max-width: 1200px;
                margin: 40px auto;
            }}
            .header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
                margin-bottom: 24px;
                flex-wrap: wrap;
                gap: 16px;
            }}
            h1 {{
                font-size: 32px;
                color: var(--brand-deep);
            }}
            .actions {{
                display: flex;
                gap: 12px;
            }}
            .btn {{
                padding: 12px 20px;
                border-radius: 12px;
                text-decoration: none;
                font-size: 14px;
                font-weight: 600;
                transition: all 0.2s;
                display: inline-block;
            }}
            .btn-primary {{
                background: var(--brand);
                color: #fff;
            }}
            .btn-primary:hover {{
                background: var(--brand-deep);
                transform: translateY(-2px);
            }}
            .btn-secondary {{
                background: var(--card);
                color: var(--text);
                border: 2px solid var(--line);
            }}
            .btn-secondary:hover {{
                border-color: var(--brand);
            }}
            .card {{
                background: var(--card);
                border-radius: 24px;
                padding: 32px;
                box-shadow: 0 16px 40px rgba(80,55,45,.08);
                overflow-x: auto;
            }}
            table {{
                width: 100%;
                border-collapse: collapse;
                min-width: 800px;
            }}
            th, td {{
                padding: 16px 12px;
                text-align: left;
                border-bottom: 1px solid var(--line);
            }}
            th {{
                background: #f9f5f2;
                font-weight: 600;
                font-size: 13px;
                text-transform: uppercase;
                letter-spacing: 0.05em;
                color: var(--muted);
            }}
            tr:last-child td {{
                border-bottom: none;
            }}
            .id-cell {{
                font-family: monospace;
                font-size: 13px;
                color: var(--muted);
            }}
            .view-link {{
                color: var(--brand);
                text-decoration: none;
                font-weight: 500;
            }}
            .view-link:hover {{
                text-decoration: underline;
            }}
            .status-badge {{
                display: inline-block;
                padding: 6px 12px;
                border-radius: 999px;
                font-size: 12px;
                font-weight: 600;
                color: #fff;
            }}
            .result-cell {{
                max-width: 300px;
                overflow: hidden;
                text-overflow: ellipsis;
                white-space: nowrap;
                font-size: 14px;
            }}
            .time-cell {{
                font-size: 13px;
                color: var(--muted);
                white-space: nowrap;
            }}
            .empty-cell {{
                text-align: center;
                padding: 48px;
                color: var(--muted);
            }}
            @media (max-width: 768px) {{
                .container {{
                    padding: 12px;
                }}
                .header {{
                    flex-direction: column;
                    align-items: flex-start;
                }}
                .card {{
                    padding: 20px;
                }}
            }}
        </style>
        <script>
            // 自动刷新
            setTimeout(() => location.reload(), 30000);
        </script>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>📋 任务列表</h1>
                <div class="actions">
                    <a href="/" class="btn btn-secondary">返回首页</a>
                    <a href="/upload" class="btn btn-primary">上传新任务</a>
                </div>
            </div>

            <div class="card">
                <table>
                    <thead>
                        <tr>
                            <th>任务ID</th>
                            <th>发送人</th>
                            <th>图片</th>
                            <th>状态</th>
                            <th>处理结果</th>
                            <th>创建时间</th>
                        </tr>
                    </thead>
                    <tbody>
                        {table}
                    </tbody>
                </table>
            </div>
        </div>
    </body>
    </html>
    """


# ================= 静态文件 =================

@app.route("/uploads/<path:filename>")
def serve_upload(filename):
    return send_from_directory(UPLOAD_DIR, filename)


# ================= 启动 =================

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
