import os
import time
import requests
from pathlib import Path
from flask import Flask, request, jsonify, Response, send_file
from flask_cors import CORS
from elasticsearch import Elasticsearch

app = Flask(__name__)
CORS(app)
es = Elasticsearch("http://10.0.10.55:9200")

OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3"
DOWNLOADS_DIR = Path.home() / "Downloads"

INDEX = "public_item_0"


def run_search(query_text, page, size):
    from_ = (page - 1) * size
    es_query = {
        "query": {
            "bool": {
                "must": (
                    {"match": {"title": query_text}}
                    if query_text
                    else {"match_all": {}}
                ),
                "filter": {
                    "terms": {"files.extension": ["geojson"]}
                },
            }
        },
        "_source": ["files", "title", "id"],
        "from": from_,
        "size": size,
    }

    result = es.search(index=INDEX, **es_query)
    hits = result["hits"]

    results = []
    for h in hits["hits"]:
        item_title = h["_source"].get("title", "")
        files = [
            {
                "file_title": f.get("name", ""),
                "file_url": f"https://figshare.com/ndownloader/files/{f['id']}",
            }
            for f in h["_source"].get("files", [])
            if f.get("extension") == "geojson" and f.get("id")
        ]
        if files:
            results.append({"item_title": item_title, "files": files})

    return hits["total"]["value"], results


@app.route("/search", methods=["GET", "POST"])
def search():
    if request.method == "GET":
        query_text = request.args.get("q", "")
        page = int(request.args.get("page", 1))
        size = min(int(request.args.get("size", 20)), 20)
    else:
        body = request.get_json(force=True) or {}
        query_text = body.get("q", "")
        page = int(body.get("page", 1))
        size = min(int(body.get("size", 20)), 20)

    total, results = run_search(query_text, page, size)
    return jsonify({"total": total, "page": page, "size": size, "results": results})


@app.route("/ai-search", methods=["GET", "POST"])
def ai_search():
    if request.method == "GET":
        prompt = request.args.get("q", "")
        page = int(request.args.get("page", 1))
        size = min(int(request.args.get("size", 20)), 20)
    else:
        body = request.get_json(force=True) or {}
        prompt = body.get("q", "")
        page = int(body.get("page", 1))
        size = min(int(body.get("size", 20)), 20)

    if not prompt:
        return jsonify({"error": "missing prompt"}), 400

    ollama_response = requests.post(OLLAMA_URL, json={
        "model": OLLAMA_MODEL,
        "prompt": (
            "You are a geospatial data search assistant. "
            "The user describes what geographic data they are looking for. "
            "Extract a concise search query (a few keywords) suitable for matching article titles in a dataset repository. "
            "Reply with ONLY the search keywords, nothing else.\n\n"
            f"User: {prompt}"
        ),
        "stream": False,
    })
    ollama_response.raise_for_status()
    query_text = ollama_response.json()["response"].strip()

    total, results = run_search(query_text, page, size)
    return jsonify({
        "interpreted_query": query_text,
        "total": total,
        "page": page,
        "size": size,
        "results": results,
    })


@app.route("/debug-file/<int:file_id>", methods=["GET"])
def debug_file(file_id):
    result = es.search(index=INDEX, query={"term": {"files.id": file_id}}, _source=["files", "title"])
    for h in result["hits"]["hits"]:
        for f in h["_source"].get("files", []):
            if f.get("id") == file_id:
                return jsonify(f)
    return jsonify({"error": "not found"}), 404


@app.route("/download/<int:file_id>", methods=["POST"])
def download_from_figshare(file_id):
    url = f"https://figshare.com/ndownloader/files/{file_id}"

    # Use figshare API v2 to resolve the actual download URL
    api_url = f"https://api.figshare.com/v2/file/download/{file_id}"
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})

    upstream = session.get(api_url, allow_redirects=True, timeout=60)
    print(f"[download] status={upstream.status_code} url={upstream.url} content-length={len(upstream.content)}")
    upstream.raise_for_status()

    # Try to get filename from Content-Disposition, fallback to file_id
    disposition = upstream.headers.get("Content-Disposition", "")
    filename = None
    for part in disposition.split(";"):
        part = part.strip()
        if part.startswith("filename="):
            filename = part[len("filename="):].strip('"').strip("'")
            break
    if not filename:
        filename = f"{file_id}.geojson"

    file_path = DOWNLOADS_DIR / filename
    file_path.write_bytes(upstream.content)
    print(f"[download] saved to {file_path} ({file_path.stat().st_size} bytes)")

    return jsonify({"filename": filename})


@app.route("/local-files", methods=["GET"])
def list_local_files():
    files = [f.name for f in DOWNLOADS_DIR.glob("*.geojson")]
    return jsonify({"files": sorted(files)})


@app.route("/local/<path:filename>", methods=["GET"])
def serve_local_file(filename):
    file_path = (DOWNLOADS_DIR / filename).resolve()
    # Security: ensure the resolved path is still inside DOWNLOADS_DIR
    if not str(file_path).startswith(str(DOWNLOADS_DIR.resolve())):
        return jsonify({"error": "forbidden"}), 403
    if not file_path.exists():
        return jsonify({"error": "not found"}), 404
    return send_file(file_path, mimetype="application/geo+json")


if __name__ == "__main__":
    app.run(debug=True, port=5000)
