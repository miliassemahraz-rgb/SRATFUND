"""Phase 0 : sondage de l'API de recherche Funding & Tenders (SEDIA)."""
import json, sys, subprocess, tempfile, os, collections
API="https://api.tech.ec.europa.eu/search-api/prod/rest/search?apiKey=SEDIA&text=***&pageSize={ps}&pageNumber={pn}"
PROG={"HORIZON":"43108390","DIGITAL":"43152860","LIFE":"43252405","INNOVFUND":"43089234","EDF":"44181033"}
def search(query, ps=100, pn=1):
    with tempfile.TemporaryDirectory() as td:
        q=os.path.join(td,"q.json"); open(q,"w").write(json.dumps(query))
        l=os.path.join(td,"l.json"); open(l,"w").write('["en"]')
        out=subprocess.run(["curl","-s","--max-time","120","-X","POST",API.format(ps=ps,pn=pn),
            "-F",f"query=<{q};type=application/json","-F",f"languages=<{l};type=application/json"],capture_output=True,text=True).stdout
    return json.loads(out)
if __name__=="__main__":
    for name,code in PROG.items():
        for typ in ["1","2","8"]:
            r=search({"bool":{"must":[{"terms":{"type":[typ]}},{"terms":{"frameworkProgramme":[code]}}]}},ps=1)
            print(name,"type",typ,"total",r.get("totalResults"))
    r=search({"bool":{"must":[{"terms":{"type":["1"]}},{"terms":{"frameworkProgramme":[PROG["DIGITAL"]]}}]}},ps=1)
    json.dump(r,open(sys.argv[1],"w"),indent=1)
