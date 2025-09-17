import os
import sys
import json
import glob
import re
import webbrowser
from flask import Flask, render_template_string, send_from_directory, request
from markupsafe import Markup, escape

app = Flask(__name__)

# --- unde rulează fișierul (dev vs exe) --------------------------------------
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# --- directorul cu exporturi, setabil dinamic din GUI -------------------------
EXPORT_DIR = None
IMAGES_DIR = None

def set_export_dir(new_dir: str):
    """Schimbă la runtime folderul din care se citesc .json-urile."""
    import os
    global EXPORT_DIR, IMAGES_DIR
    if not new_dir:
        return
    new_dir = os.path.normpath(new_dir)
    if not os.path.isdir(new_dir):
        print(f"[visualize_chat] Director inexistent: {new_dir}")
        return
    EXPORT_DIR = new_dir
    IMAGES_DIR = os.path.join(EXPORT_DIR, "images")
    app.config["EXPORT_DIR"] = EXPORT_DIR
    app.config["IMAGES_DIR"] = IMAGES_DIR
    print(f"[visualize_chat] Switched EXPORT_DIR -> {EXPORT_DIR}")

@app.route('/health')
def health():
    return {"export_dir": EXPORT_DIR}, 200

# --- utilitare ----------------------------------------------------------------
def get_all_chats():
    chat_files = glob.glob(os.path.join(EXPORT_DIR, "*.json"))
    chats = []
    for file_path in chat_files:
        if "image_summary" in file_path:
            continue
        filename = os.path.basename(file_path)
        chat_name = os.path.splitext(filename)[0]
        chats.append({"id": filename, "name": chat_name})
    chats.sort(key=lambda x: x["name"])
    return chats

HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Teams Chat Visualization</title>
<style>
:root {
  --primary-color:#ff6b00; --primary-dark:#e05a00; --secondary-color:#333;
  --background-light:#f7f7f7; --background-white:#fff; --accent-light:#ffe0cc;
  --text-light:#fff; --text-dark:#333; --border-color:#e0e0e0; --active-color:#ffcca3;
}
body {font-family:Arial,sans-serif; background:var(--background-light); margin:0; height:100vh; display:flex;}
.sidebar {width:300px; background:var(--secondary-color); color:var(--text-light); display:flex; flex-direction:column; padding:10px; box-shadow:2px 0 5px rgba(0,0,0,.1);}
.sidebar h2{margin:0 0 10px 0; padding:10px; border-bottom:1px solid rgba(255,255,255,.2);}
.filter-container{padding:10px; margin-bottom:10px; background:rgba(255,255,255,.1); border-radius:4px;}
.filter-input{width:100%; padding:8px; border:none; border-radius:4px; background:rgba(255,255,255,.2); color:var(--text-light);}
.filter-input::placeholder{color:rgba(255,255,255,.7);}
.chat-list{list-style:none; margin:0; padding:0;}
.chat-list li{padding:10px 15px; border-radius:4px; margin-bottom:5px; cursor:pointer; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
.chat-list li:hover{background:rgba(255,255,255,.1);}
.chat-list li.active{background:var(--primary-color); font-weight:bold;}
.chat-list a{color:var(--text-light); text-decoration:none; display:block;}
.main-content{flex:1; overflow:auto; padding:20px;}
.chat-container{max-width:900px; margin:0 auto; background:var(--background-white); border-radius:8px; box-shadow:0 2px 8px rgba(0,0,0,.1); padding:24px;}
.chat-container h2{color:var(--primary-color); margin-top:0; padding-bottom:15px; border-bottom:1px solid var(--border-color);}
.message{margin-bottom:24px; padding-bottom:12px; border-bottom:1px solid var(--border-color);}
.author{font-weight:bold; color:var(--primary-color);}
.timestamp{color:#888; font-size:.9em; margin-left:8px;}
.content{margin:8px 0; white-space:pre-line;}
.images img{max-height:200px; margin-right:6px; vertical-align:middle; border-radius:4px; border:1px solid var(--border-color);}
.attachments .attachment{display:inline-block; background:var(--accent-light); color:var(--primary-dark); padding:4px 8px; border-radius:4px; margin-right:6px; font-size:.95em;}
.welcome-message{text-align:center; padding:50px 20px; color:var(--text-dark);}
.hidden{display:none;}
</style>
</head>
<body>
  <div class="sidebar">
    <h2>Chat Backup Visualization</h2>
    <div class="filter-container">
      <input type="text" class="filter-input" id="chatFilter" placeholder="Filter chat names..." autocomplete="off">
    </div>
    <form action="{{ url_for('search') }}" method="get" style="padding:10px;">
      <input type="text" name="q" class="filter-input" placeholder="Search all chats..." value="{{ search_query|default('') }}" style="margin-bottom:8px;">
      <button type="submit" style="width:100%;background:var(--primary-color);color:#fff;border:none;padding:8px;border-radius:4px;cursor:pointer;">Search</button>
    </form>
    <ul class="chat-list" id="chatList">
      {% for chat in all_chats %}
        <li {% if current_chat_id == chat.id %}class="active"{% endif %} data-chat-name="{{ chat.name.lower() }}">
          <a href="{{ url_for('show_specific_chat', chat_id=chat.id) }}">{{ chat.name }}</a>
        </li>
      {% endfor %}
    </ul>
  </div>
  <div class="filter-container" style="font-size:12px;opacity:0.85;margin-top:8px;">
    <div><b>Dir:</b> {{ export_dir }}</div>
  </div>

  <div class="main-content">
    {% if search_results %}
      <div class="chat-container">
        <h2>Search Results for "{{ search_query }}"</h2>
        {% for result in search_results %}
          <div class="message">
            <span class="author">{{ result.author }}</span>
            <span class="timestamp">{{ result.timestamp }}</span>
            <span style="font-size:.9em;color:#888;">in <b>{{ result.chat_name }}</b></span>
            <div class="content">{{ result.content|safe }}</div>
          </div>
        {% endfor %}
      </div>
    {% elif messages %}
      <div class="chat-container">
        <h2>{{ chat_name }}</h2>
        {% for msg in messages %}
          <div class="message">
            <span class="author">{{ msg.author }}</span>
            <span class="timestamp">{{ msg.timestamp }}</span>
            <div class="content">{{ msg.content }}</div>
            {% if msg.images %}
              <div class="images">
                {% for img in msg.images %}
                  {% if img.src.startswith('http') %}
                    <img src="{{ img.src }}" alt="{{ img.alt }}" title="{{ img.title }}" width="{{ img.width }}" height="{{ img.height }}">
                  {% elif img.local_path %}
                    <img src="{{ img.local_path }}" alt="{{ img.alt }}" title="{{ img.title }}" width="{{ img.width }}" height="{{ img.height }}">
                  {% endif %}
                {% endfor %}
              </div>
            {% endif %}
            {% if msg.attachments %}
              <div class="attachments">
                {% for att in msg.attachments %}
                  <span class="attachment">{{ att }}</span>
                {% endfor %}
              </div>
            {% endif %}
          </div>
        {% endfor %}
      </div>
    {% else %}
      <div class="welcome-message">
        <h2>Teams Chat Visualization</h2>
        <p>Please select a chat from the list on the left to view messages or use the search above.</p>
      </div>
    {% endif %}
  </div>

<script>
document.addEventListener('DOMContentLoaded', function() {
  const filterInput = document.getElementById('chatFilter');
  const chatItems = document.querySelectorAll('#chatList li');
  filterInput.addEventListener('input', function() {
    const filterText = this.value.toLowerCase().trim();
    chatItems.forEach(function(item) {
      const chatName = item.getAttribute('data-chat-name');
      if (chatName.includes(filterText)) item.classList.remove('hidden'); else item.classList.add('hidden');
    });
  });
  document.addEventListener('keydown', function(e){
    if ((e.ctrlKey || e.metaKey) && e.key === 'f'){ e.preventDefault(); filterInput.focus(); }
  });
});
</script>
</body>
</html>
"""

# --- rute Flask ---------------------------------------------------------------
@app.route("/")
def index():
    all_chats = get_all_chats()   # <— asta lipsea
    return render_template_string(
        HTML_TEMPLATE,
        all_chats=all_chats,
        messages=None,
        chat_name=None,
        current_chat_id=None,
        export_dir=EXPORT_DIR
    )



@app.route("/search")
def search():
    query = request.args.get("q", "").strip()
    all_chats = get_all_chats()
    results = []
    if query:
        pattern = re.compile(re.escape(query), re.IGNORECASE)
        for chat in all_chats:
            chat_file = os.path.join(EXPORT_DIR, chat["id"])
            try:
                with open(chat_file, encoding="utf-8") as f:
                    chat_data = json.load(f)
            except Exception:
                continue
            for msg in chat_data:
                content = msg.get("content", "")
                if pattern.search(content):
                    highlighted = pattern.sub(lambda m: f'<mark style="background:var(--active-color);">{escape(m.group(0))}</mark>', content)
                    results.append({
                        "author": msg.get("author", ""),
                        "timestamp": msg.get("timestamp", ""),
                        "content": highlighted,
                        "chat_name": chat["name"],
                    })
    return render_template_string(
            HTML_TEMPLATE,
            all_chats=all_chats,
            search_results=results,
            search_query=query,
            messages=None,
            chat_name=None,
            current_chat_id=None,
            export_dir=EXPORT_DIR
        )


@app.route("/chat/<chat_id>")
def show_specific_chat(chat_id):
    chat_file = os.path.join(EXPORT_DIR, chat_id)
    all_chats = get_all_chats()
    try:
        with open(chat_file, encoding="utf-8") as f:
            chat_data = json.load(f)
    except Exception as e:
        return f"Error loading chat file: {e}", 500

    if not chat_data:
        return "No messages found.", 404

    chat_name = chat_data[0].get("chat_name", os.path.splitext(chat_id)[0]) if chat_data else os.path.splitext(chat_id)[0]

    # Linkify content + normalize image local_path pentru servire
    url_pattern = re.compile(r"(https?://[\w\-\.\?&=/#%]+)")
    for msg in chat_data:
        for img in msg.get("images", []):
            if img.get("local_path"):
                local_path = img["local_path"]
                if os.path.isabs(local_path):
                    idx = local_path.replace("\\", "/").find("images")
                    img["local_path"] = local_path[idx + 7:].replace("\\", "/") if idx != -1 else os.path.basename(local_path)
                else:
                    img["local_path"] = local_path.replace("\\", "/")
        if msg.get("content"):
            msg["content"] = Markup(url_pattern.sub(lambda m: f'<a href="{m.group(1)}" target="_blank">{m.group(1)}</a>', msg["content"]))

    return render_template_string(
            HTML_TEMPLATE,
            all_chats=all_chats,
            messages=chat_data,
            chat_name=chat_name,
            current_chat_id=chat_id,
            export_dir=EXPORT_DIR
        )


@app.route("/chat/teams_complete_export/images/<path:filename>")
def serve_image(filename):
    parts = filename.split("/")
    if len(parts) > 1:
        chat_folder = parts[0]
        image_name = "/".join(parts[1:])
        return send_from_directory(os.path.join(IMAGES_DIR, chat_folder), image_name)
    return send_from_directory(IMAGES_DIR, filename)

if __name__ == "__main__":
    port = 5000
    url = f"http://127.0.0.1:{port}/"
    webbrowser.open(url)
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
