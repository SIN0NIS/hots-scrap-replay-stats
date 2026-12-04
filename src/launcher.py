# HotSDonut.exe starts here. Everything but this loader and the Python runtime can be renewed from hotscrap.com
# without a new exe: a "code pack" (zip of the program's source files, the same ones built into the exe) listed by a
# signed manifest (donut/code/latest.json). Only a manifest signed with the maintainer's key (codesign.py; the public
# key is below) is used, and only a zip whose SHA-256 the manifest names: a hacked site or download cannot run code.
#   start: fetch the manifest (a few seconds at most; offline -> the packs already here) -> the newest verified code
#   (newer than the built-in) is unpacked to %LOCALAPPDATA%\SinonisReplay\code\<version> and imported in place of the
#   built-in modules -> donut_app.main(). If it fails to start, the built-in code runs and that pack is skipped.
#   SINONIS_CODE=builtin: always the built-in code; SINONIS_CODE_URL: another manifest url (tests).
# A manifest also names the newest exe (the program tells the user when a new one is out: only for what a code pack
# can't fix, see min_launcher).
import os, sys, json, zipfile, hashlib, pathlib, shutil, traceback, urllib.request
import importlib.abc, importlib.machinery
import codesign

LAUNCHER = 1             # the loader's own version: a code pack that needs a newer one names it (min_launcher)
URL = os.environ.get("SINONIS_CODE_URL") or "https://hotscrap.com/donut/code/latest.json"
HOME = pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home()) / "SinonisReplay" / "code"
BASE = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent))
SKIP = {"launcher", "codesign"}
PUBKEY = "a9cc22bc74aa8f469cfa1fbd15118aaabdebf848e7909a97eaa38b5af57ede86066942fcf336150d065ebc986db3412dc1d33cc73c6ca655f663c6665e47da949ab7fa4baa7f418583b40b09caef0cf0c5a717e0f72c0a543f8fac5345e1af58abf89f6b1f5751e72431813fd5927b0f6e628736fb7c2d4a0d5a7cd18b9f216d99811c80756822a177dcc474828b59e252b5a4582b48a96a361bbb2faa0bf79415c9d2d7b88301949d85dca2ab6b860c03da5cfa3956017a07947a99823707f6a270051d27ba0db9b5574f772ef179ab0fa15746d7cf7405dfdafa3e0134595ec29691d3203f007985cdd3bf3e3bd51fcafbe1390cba4de672a31784c6cdf773300f2b9186b122c84bcebb8011df2c9af5d6ca536289a9ad9f30a1ff7fd16453ae01a4d9c8e6b6fc724c1a6f6f99a8fa5852af8ede2ee88c7616d29109f01a0fd66ccbe7c3d62f32de5c4e0e5385b5468d2018fd1ea0f8bd3159f3808cdbbc94fa35292857027c095ed4756825cad450a8f72fa42ffc17077317ad1c02e395b9"


def builtin():
    try:
        return json.loads((BASE / "code_version.json").read_text("utf-8"))
    except Exception:
        return {"code": 0, "exe": "0"}


def _ver(s):
    return tuple(int(x) for x in str(s).split(".") if x.isdigit())


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def trusted(man):
    return (isinstance(man, dict) and codesign.verify(codesign.canonical(man), man.get("sig"), PUBKEY)
            and int(man.get("min_launcher", 1)) <= LAUNCHER and isinstance(man.get("code"), int))


def fetch(timeout=4):
    """the manifest online -> saved as HOME/latest.json; its code pack downloaded when newer than what is here"""
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "HotSDonut"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            man = json.loads(r.read().decode("utf-8"))
    except Exception:
        return
    if not trusted(man):
        return
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "latest.json").write_text(json.dumps(man), "utf-8")
    z = HOME / f"code-{man['code']}.zip"
    if man["code"] <= builtin()["code"] or (z.exists() and _sha(z) == man["sha256"]):
        return
    try:
        req = urllib.request.Request(URL.rsplit("/", 1)[0] + "/" + man["zip"], headers={"User-Agent": "HotSDonut"})
        with urllib.request.urlopen(req, timeout=max(timeout, 20)) as r:
            raw = r.read()
        if hashlib.sha256(raw).hexdigest() != man["sha256"]:
            return
        tmp = z.with_suffix(".part")
        tmp.write_bytes(raw)
        tmp.replace(z)
        (HOME / f"code-{man['code']}.json").write_text(json.dumps(man), "utf-8")
    except Exception:
        pass


def candidates():
    """verified code packs here, newest first: [(version, zip, manifest)]"""
    out = []
    for f in HOME.glob("code-*.json") if HOME.exists() else []:
        try:
            man = json.loads(f.read_text("utf-8"))
        except Exception:
            continue
        z = HOME / f"code-{man.get('code')}.zip"
        if trusted(man) and z.exists() and not (HOME / f"bad-{man['code']}").exists() and _sha(z) == man["sha256"]:
            out.append((man["code"], z, man))
    return sorted(out, key=lambda x: -x[0])


class _Finder(importlib.abc.MetaPathFinder):
    """the code pack's modules before the built-in (frozen) ones of the same name"""

    def __init__(self, dirs):
        self.dirs = [str(d) for d in dirs]
        self.names = {p.stem for d in dirs for p in pathlib.Path(d).glob("*.py")} - SKIP

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in self.names:
            return None
        return importlib.machinery.PathFinder.find_spec(name, self.dirs if "." not in name else path)


def unpack(code, z, man):
    d = HOME / str(code)
    if (d / ".sha256").exists() and (d / ".sha256").read_text() == man["sha256"]:
        return d
    tmp = HOME / f"{code}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(z) as zf:
        for n in zf.namelist():
            if n.startswith(("/", "\\")) or ".." in pathlib.PurePosixPath(n).parts:
                raise ValueError("bad path in code pack: " + n)
        zf.extractall(tmp)
    shutil.rmtree(d, ignore_errors=True)
    tmp.rename(d)
    (d / ".sha256").write_text(man["sha256"])
    return d


def run():
    b = builtin()
    os.environ["HOTSDONUT_EXE"] = b.get("exe", "0")
    os.environ["HOTSDONUT_CODE"] = str(b.get("code", 0))
    if os.environ.get("SINONIS_CODE") != "builtin":
        fetch()
        try:
            latest = json.loads((HOME / "latest.json").read_text("utf-8"))
            if trusted(latest) and _ver(latest.get("exe", "0")) > _ver(b.get("exe", "0")):
                os.environ["HOTSDONUT_EXE_NEW"] = latest["exe"]
        except Exception:
            pass
        for code, z, man in candidates():
            if code <= b.get("code", 0):
                break
            finder = None
            try:
                d = unpack(code, z, man)
                finder = _Finder([d, d / "vendor"])
                sys.meta_path.insert(0, finder)
                sys.path[:0] = [str(d), str(d / "vendor")]
                import donut_app
                os.environ["HOTSDONUT_CODE"] = str(code)
                os.environ["HOTSDONUT_CODE_DIR"] = str(d)
                return donut_app.main()
            except Exception:
                (HOME / f"bad-{code}").write_text(traceback.format_exc(), "utf-8")
                if finder:
                    sys.meta_path.remove(finder)
                    sys.path[:] = [p for p in sys.path if p not in (str(d), str(d / "vendor"))]
                    for n in list(sys.modules):
                        if n.split(".")[0] in finder.names:
                            del sys.modules[n]
    import donut_app
    return donut_app.main()


if __name__ == "__main__":
    run()
