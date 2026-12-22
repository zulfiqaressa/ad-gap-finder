"""Load sites in real headless Chrome and save every URL they request.

Used only to check the scanner. Usage: python3 tests/chrome_truth.py out.json domain [domain ...]
"""
import concurrent.futures as cf, json, os, re, shutil, subprocess, sys, tempfile

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")

def load(domain, seconds=13):
    tmp = tempfile.mkdtemp(prefix="adgap-")
    log = os.path.join(tmp, "net.json")
    p = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--mute-audio",
                          "--user-data-dir=" + os.path.join(tmp, "p"), "--user-agent=" + UA,
                          "--log-net-log=" + log, "--remote-debugging-port=0", "https://" + domain],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        p.wait(seconds)
    except subprocess.TimeoutExpired:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill(); p.wait()
    text = open(log, errors="ignore").read() if os.path.exists(log) else ""
    shutil.rmtree(tmp, ignore_errors=True)
    return domain, sorted(set(re.findall(r'"url":"(https?://[^"]+)"', text)))

if __name__ == "__main__":
    out, domains = sys.argv[1], sys.argv[2:]
    with cf.ThreadPoolExecutor(5) as pool:
        data = dict(pool.map(load, domains))
    json.dump(data, open(out, "w"))
    print(len(data), "sites saved")
