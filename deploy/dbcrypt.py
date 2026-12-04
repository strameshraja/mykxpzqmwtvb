"""Move app.db between PC and server safely: compress + encrypt with a passphrase you type (AES via cryptography/Fernet).
   PC:      python deploy\\dbcrypt.py pack   app.db  app.db.enc
   server:  .venv/bin/python deploy/dbcrypt.py unpack app.db.enc app.db
The .enc file is useless without the passphrase, so it can travel through Git / any upload. Delete it afterwards."""
import base64, getpass, gzip, hashlib, os, sys
from cryptography.fernet import Fernet, InvalidToken

def key(pw, salt):
    return base64.urlsafe_b64encode(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 600_000))

def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("pack", "unpack"):
        sys.exit(__doc__)
    mode, src, dst = sys.argv[1:]
    if mode == "pack":
        pw = getpass.getpass("Choose a passphrase (12+ characters): ")
        if len(pw) < 12 or pw != getpass.getpass("Type it again: "):
            sys.exit("Passphrases differ or too short - nothing written.")
        salt = os.urandom(16)
        data = gzip.compress(open(src, "rb").read(), 6)
        open(dst, "wb").write(b"DBC1" + salt + Fernet(key(pw, salt)).encrypt(data))
        print(f"{src} ({os.path.getsize(src)//1024} KB) -> {dst} ({os.path.getsize(dst)//1024} KB, encrypted)")
    else:
        blob = open(src, "rb").read()
        if blob[:4] != b"DBC1":
            sys.exit("Not a file made by dbcrypt.py pack")
        pw = getpass.getpass("Passphrase: ")
        try:
            data = gzip.decompress(Fernet(key(pw, blob[4:20])).decrypt(blob[20:]))
        except InvalidToken:
            sys.exit("Wrong passphrase - nothing written.")
        if os.path.exists(dst):
            os.replace(dst, dst + ".old")
            print(f"existing {dst} kept as {dst}.old")
        open(dst, "wb").write(data)
        print(f"{dst} restored ({len(data)//1024} KB)")

if __name__ == "__main__":
    main()
