"""Read-only stdio MCP interface to the same manual index used by support tickets."""
import json
import sys
from storage import database, initialize
from relay_tools import search_manuals

TOOL={"name":"search_manuals","description":"Retrieve page-cited passages from the Relay support manuals.",
      "inputSchema":{"type":"object","properties":{"query":{"type":"string","minLength":1,"maxLength":3000}},"required":["query"],"additionalProperties":False}}
def dispatch(message):
    method=message.get("method")
    if method=="initialize":
        return {"protocolVersion":"2024-11-05","capabilities":{"tools":{}},"serverInfo":{"name":"relay-manuals","version":"1.0"}}
    if method=="ping":return {}
    if method=="tools/list":return {"tools":[TOOL]}
    if method=="tools/call":
        params=message.get("params",{})
        args=params.get("arguments",{})
        query=args.get("query") if isinstance(args,dict) else None
        if params.get("name")!=TOOL["name"] or not isinstance(query,str) or not 1<=len(query.strip())<=3000 or set(args)!={"query"}:
            raise ValueError("Invalid manual search parameters")
        with database() as db:
            result=search_manuals(db,query)
        return {"content":[{"type":"text","text":json.dumps(result)}]}
    raise KeyError("Unknown method")

def main():
    initialize()
    for line in sys.stdin:
        ident=None
        try:
            message=json.loads(line)
            if not isinstance(message,dict) or message.get("jsonrpc")!="2.0":
                raise ValueError("Invalid JSON-RPC request")
            if "id" not in message:continue
            ident=message["id"]
            result={"result":dispatch(message)}
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            result={"error":{"code":-32601 if isinstance(exc,KeyError) else -32602,"message":str(exc)}}
        print(json.dumps({"jsonrpc":"2.0","id":ident,**result}),flush=True)
if __name__=="__main__":main()
