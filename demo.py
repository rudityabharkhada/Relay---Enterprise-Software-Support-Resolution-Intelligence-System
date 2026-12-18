"""Run the guided live demonstration against an isolated temporary database."""
import os
import tempfile
from pathlib import Path
import uvicorn
from fastapi.responses import FileResponse
from app import app
from storage import ROOT

@app.get("/demo", include_in_schema=False)
def demo_page():
    return FileResponse(ROOT/"demo.html")

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as directory:
        os.environ["SUPPORT_DB"]=str(Path(directory)/"demo.sqlite3")
        for key in ("RELAY_AUTH_MODE","RELAY_OPERATOR_PASSWORD","RELAY_VIEWER_PASSWORD"):
            os.environ.pop(key,None)
        print("Open http://127.0.0.1:8766/demo for the live walkthrough.",flush=True)
        uvicorn.run(app,host="127.0.0.1",port=8766,proxy_headers=False)
