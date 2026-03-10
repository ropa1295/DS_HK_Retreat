from flask import Flask, request, jsonify
from flask_cors import CORS
from elasticsearch import Elasticsearch

app = Flask(__name__)
CORS(app)
es = Elasticsearch("http://10.0.10.55:9200")

INDEX = "public_item_0"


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
        "_source": ["files", "title"],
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
            results.append({
                "item_title": item_title,
                "files": files,
            })

    return jsonify({
        "total": hits["total"]["value"],
        "page": page,
        "size": size,
        "results": results,
    })


if __name__ == "__main__":
    app.run(debug=True, port=5000)
