import json, sys
from stdio_rpc import StdioClient

def main():
    s = StdioClient("rustgis-cli", ["mcp", "--data", "data/real/columbia_sample.gpkg", "--yes"])
    s.initialize()
    for q in sys.argv[1:]:
        kind, arg = q.split(":", 1)
        res = s.call_tool(kind, json.loads(arg))
        for c in res.content:
            print((c.text or c.type)[:2500])
    s.close()

if __name__ == "__main__":
    main()
