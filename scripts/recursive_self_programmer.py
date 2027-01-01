"""Bounded self-programming loop for Stella, executed only in GitHub Actions."""
from __future__ import annotations
import json, os, re, subprocess, sys, urllib.error, urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
MODEL=os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite")
ALLOWED=re.compile(r"^(?:main\.py|stella/[A-Za-z0-9_.-]+\.py)$")
MAX_SOURCE,MAX_PATCH,MAX_FILES,MAX_ATTEMPTS=85000,55000,6,3
def run(args,timeout=600):
    env=os.environ.copy(); env.pop("GEMINI_API_KEY",None); env.pop("GITHUB_TOKEN",None)
    return subprocess.run(args,cwd=ROOT,text=True,capture_output=True,timeout=timeout,env=env)
def snapshot():
    result=run(["git","ls-files","--","main.py","stella"]); chunks=[]; total=0
    for name in result.stdout.splitlines():
        if not ALLOWED.fullmatch(name) or not Path(name).is_file(): continue
        block=f"\n\n===== {name} =====\n"+Path(name).read_text(encoding="utf-8",errors="replace")
        if total+len(block)>MAX_SOURCE: break
        chunks.append(block); total+=len(block)
    return "".join(chunks)
def ask(prompt):
    key=os.getenv("GEMINI_API_KEY","").strip()
    if not key: raise RuntimeError("Falta el secreto GEMINI_API_KEY en GitHub Actions.")
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    payload={"contents":[{"role":"user","parts":[{"text":prompt}]}],
      "generationConfig":{"temperature":0.15,"responseMimeType":"application/json","maxOutputTokens":12000}}
    req=urllib.request.Request(url,data=json.dumps(payload).encode(),
      headers={"Content-Type":"application/json","x-goog-api-key":key},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=90) as response: data=json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Gemini HTTP {exc.code}: {exc.read(2000).decode(errors='replace')}") from exc
    candidates=data.get("candidates") or []
    parts=((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
    raw="\n".join(str(p.get("text","")) for p in parts).strip()
    if not raw: raise RuntimeError("Gemini no devolvió propuesta.")
    result=json.loads(raw)
    if not isinstance(result,dict): raise RuntimeError("Respuesta JSON inválida.")
    return {"title":str(result.get("title","Mejora propuesta por Stella"))[:100],
      "summary":str(result.get("summary","Propuesta validada."))[:1800],"patch":str(result.get("patch","")).strip()}
def validate(patch):
    if not patch or len(patch)>MAX_PATCH: raise RuntimeError("Parche vacío o demasiado grande.")
    paths=set()
    for line in patch.splitlines():
        if line.startswith(("--- ","+++ ")):
            raw=line[4:].split("\t",1)[0].strip()
            if raw=="/dev/null": continue
            path=raw[2:] if raw.startswith(("a/","b/")) else raw
            if not ALLOWED.fullmatch(path): raise RuntimeError(f"Ruta no permitida: {path}")
            paths.add(path)
        elif line.startswith("diff --git "):
            fields=line.split()
            if len(fields)!=4: raise RuntimeError("Cabecera diff inválida.")
            for raw in fields[2:]:
                path=raw[2:] if raw.startswith(("a/","b/")) else raw
                if not ALLOWED.fullmatch(path): raise RuntimeError(f"Ruta no permitida: {path}")
                paths.add(path)
    if not paths or len(paths)>MAX_FILES: raise RuntimeError("El parche debe cambiar 1–6 archivos permitidos.")
    if re.search(r"(?im)^\+\s*(?:os\.system|subprocess\.(?:run|Popen|call)|eval|exec)\s*\(",patch):
        raise RuntimeError("Operación dinámica de ejecución rechazada.")
def output(changed,title="",summary=""):
    target=os.getenv("GITHUB_OUTPUT")
    if target:
        with open(target,"a",encoding="utf-8") as f:
            f.write(f"changed={'true' if changed else 'false'}\n")
            f.write("title="+title.replace("\n"," ").replace("\r"," ")[:100]+"\n")
            f.write("summary="+summary.replace("\n"," ").replace("\r"," ")[:1800]+"\n")
def test_candidate():
    c=run([sys.executable,"-m","compileall","-q","main.py","stella"],120)
    if c.returncode: return False,(c.stdout+c.stderr)[-12000:]
    t=run([sys.executable,"-m","pytest","-q"],600)
    return t.returncode==0,(t.stdout+"\n"+t.stderr)[-18000:]
def main():
    baseline=run([sys.executable,"-m","pytest","-q"],600)
    if baseline.returncode:
        print("Versión base no supera pruebas; no se modifica.")
        output(False,summary="La versión base falló; no se modificó el código."); return
    failure=""; title=""; summary=""
    for attempt in range(1,MAX_ATTEMPTS+1):
        prompt=f"""Eres el motor de autoprogramación de Stella, bot Python de Anarchy.
Analiza el código real y busca UNA mejora pequeña, concreta y de alto valor.
No inventes módulos. No cambies economía, Qdrant, persistencia, autenticación, secretos,
despliegue, CI, permisos ni pruebas. No añadas dependencias ni telemetría personal.
Solo modifica main.py o archivos Python existentes dentro de stella/. No uses eval/exec,
subprocess ni ejecución dinámica. Devuelve exclusivamente JSON con title, summary, patch.
patch debe ser diff unificado git aplicable con git apply, o cadena vacía si no hay mejora segura.
Máximo seis archivos. No debilites pruebas. Intento {attempt}/{MAX_ATTEMPTS}.
{("La propuesta anterior falló. Corrige el código sin debilitar pruebas:\n"+failure) if failure else ""}
CÓDIGO ACTUAL:
{snapshot()}"""
        proposal=ask(prompt); title,summary=proposal["title"],proposal["summary"]; patch=proposal["patch"]
        if not patch:
            print("No se encontró una mejora segura."); output(False,title,summary); return
        try:
            validate(patch)
            check=subprocess.run(["git","apply","--check","-"],input=patch,cwd=ROOT,text=True,
              capture_output=True,timeout=30)
            if check.returncode: raise RuntimeError(check.stderr[-4000:])
            applied=subprocess.run(["git","apply","-"],input=patch,cwd=ROOT,text=True,
              capture_output=True,timeout=30)
            if applied.returncode: raise RuntimeError(applied.stderr[-4000:])
        except Exception as exc:
            failure=f"Parche rechazado: {type(exc).__name__}: {exc}"; print(failure); continue
        passed,details=test_candidate(); whitespace=run(["git","diff","--check"],30)
        if passed and whitespace.returncode==0:
            print("Mejora validada:\n"+run(["git","diff","--stat"],30).stdout)
            output(True,title,summary); return
        failure="Las pruebas o diff check fallaron. Corrige sin editar pruebas:\n"+details+whitespace.stderr[-3000:]
        print(f"Intento {attempt} no pasó; se solicita corrección.")
    run(["git","reset","--hard","HEAD"],30)
    print("Ninguna propuesta pasó; se restauró el árbol original.")
    output(False,title,"Las propuestas fallaron; se restauró el código original.")
if __name__=="__main__":
    try: main()
    except Exception as exc:
        print(f"Automejora detenida de forma segura: {type(exc).__name__}: {exc}")
        output(False,summary=f"Proceso detenido: {type(exc).__name__}.")
