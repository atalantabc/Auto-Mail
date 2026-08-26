import argparse
import base64
import ctypes
from ctypes import wintypes
import html
import json
import re
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from pathlib import Path
from string import Template
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


CONFIG_PATH = Path(__file__).with_name("config.json")
DEFAULTS = {
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "email": "",
    "from_name": "",
    "subject": "Proposta per $name$",
    "body": (
        "Buongiorno $name$,\n\n"
        "ho visto la vostra attività a $zone$. $situation$\n\n"
        "Vorrei proporvi un breve confronto senza impegno.\n\n"
        "Cordiali saluti"
    ),
    "html": False,
    "delay_seconds": 2,
}


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def protect_password(password):
    if not password:
        return ""
    raw = password.encode("utf-8")
    source = DataBlob(len(raw), ctypes.cast(ctypes.create_string_buffer(raw), ctypes.POINTER(ctypes.c_char)))
    result = DataBlob()
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)
    ):
        raise ctypes.WinError()
    try:
        return base64.b64encode(ctypes.string_at(result.data, result.size)).decode("ascii")
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


def unprotect_password(encrypted):
    if not encrypted:
        return ""
    raw = base64.b64decode(encrypted)
    source = DataBlob(len(raw), ctypes.cast(ctypes.create_string_buffer(raw), ctypes.POINTER(ctypes.c_char)))
    result = DataBlob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)
    ):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(result.data, result.size).decode("utf-8")
    finally:
        ctypes.windll.kernel32.LocalFree(result.data)


def load_config():
    try:
        config = DEFAULTS | json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        config["password"] = unprotect_password(config.get("password_encrypted", ""))
        return config
    except (FileNotFoundError, json.JSONDecodeError, ValueError, OSError):
        return DEFAULTS.copy()


def clean_markdown(value):
    value = re.sub(r"\*\*|__", "", value).replace(r"\@", "@").strip()
    match = re.search(r"\[([^]]+)]\(mailto:([^)]+)\)", value, re.I)
    return match.group(2).strip() if match else value


def parse_contacts(text):
    contacts = []
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 3 or cells[0].startswith("-") or cells[0] == "#":
            continue
        cleaned = [clean_markdown(cell) for cell in cells]
        email_index = next((i for i, value in enumerate(cleaned)
                            if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value)), None)
        if email_index is None:
            continue
        email = cleaned[email_index]
        old_format = len(cells) >= 5 and email_index == len(cells) - 1
        contacts.append({
            "name": cleaned[1],
            "zone": cleaned[2] if old_format else "",
            "situation": cleaned[3] if old_format or email_index == 2 and len(cleaned) > 3 else "",
            "email": email,
        })
    return contacts


def render(template, contact):
    return Template(template.replace("$name$", "${name}")
                    .replace("$zone$", "${zone}")
                    .replace("$situation$", "${situation}")
                    .replace("$intro$", "${situation}")
                    .replace("$email$", "${email}")).safe_substitute(contact)


def normalize_html(value):
    lines = [line for line in value.replace(r"\<", "<").replace(r"\>", ">").splitlines()
             if line.strip().replace(r"\`", "`") != "```"]
    return "\n".join(lines).replace("&#x20;", " ")


def html_to_text(value):
    value = re.sub(r"<\s*br\s*/?>|</\s*p\s*>|</\s*div\s*>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", "", value)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(value)).strip()


def smtp_connect(config, password):
    host, port = config["smtp_host"], int(config["smtp_port"])
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30)
    else:
        server = smtplib.SMTP(host, port, timeout=30)
        server.ehlo()
        server.starttls(context=ssl.create_default_context())
        server.ehlo()
    server.login(config["email"], password)
    return server


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Auto-Mail Sender")
        self.geometry("900x650")
        self.minsize(720, 520)
        self.config_data = load_config()
        self.contacts = []
        self.html_var = tk.BooleanVar(value=bool(self.config_data.get("html", False)))
        self._build()

    def _build(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        fields = [
            ("Server SMTP", "smtp_host", False), ("Porta", "smtp_port", False),
            ("Email", "email", False), ("Password app", "password", True),
            ("Nome mittente", "from_name", False), ("Pausa (s)", "delay_seconds", False),
            ("Oggetto", "subject", False),
        ]
        self.vars = {}
        for row, (label, key, secret) in enumerate(fields):
            ttk.Label(top, text=label).grid(row=row, column=0, sticky="w", pady=2)
            value = str(self.config_data.get(key, ""))
            var = tk.StringVar(value=value)
            self.vars[key] = var
            ttk.Entry(top, textvariable=var, show="*" if secret else "").grid(
                row=row, column=1, sticky="ew", padx=(8, 0), pady=2)
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Testo ($name$, $email$, $intro$, $zone$, $situation$)").grid(
            row=len(fields), column=0, columnspan=2, sticky="w", pady=(8, 2))
        self.body = tk.Text(top, height=9, wrap="word")
        self.body.insert("1.0", self.config_data["body"])
        self.body.grid(row=len(fields) + 1, column=0, columnspan=2, sticky="nsew")
        top.rowconfigure(len(fields) + 1, weight=1)

        buttons = ttk.Frame(self, padding=(10, 0, 10, 8))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Apri lista Markdown", command=self.open_list).pack(side="left")
        ttk.Button(buttons, text="Salva config", command=self.save_config).pack(side="left", padx=6)
        ttk.Button(buttons, text="Prova collegamento", command=self.test_connection).pack(side="left")
        ttk.Button(buttons, text="Anteprima", command=self.preview).pack(side="left", padx=6)
        ttk.Checkbutton(buttons, text="Email HTML", variable=self.html_var).pack(side="left")
        self.send_button = ttk.Button(buttons, text="Invia tutte", command=self.send_all)
        self.send_button.pack(side="right")

        self.table = ttk.Treeview(self, columns=("name", "zone", "email"), show="headings", height=9)
        for key, title, width in (("name", "Attività", 280), ("zone", "Zona", 160), ("email", "Email", 280)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width)
        self.table.pack(fill="both", expand=True, padx=10)
        self.status = tk.StringVar(value="Apri una lista Markdown.")
        ttk.Label(self, textvariable=self.status, padding=10).pack(fill="x")

    def current_config(self):
        return {
            "smtp_host": self.vars["smtp_host"].get().strip(),
            "smtp_port": int(self.vars["smtp_port"].get()),
            "email": self.vars["email"].get().strip(),
            "from_name": self.vars["from_name"].get().strip(),
            "subject": self.vars["subject"].get(),
            "body": self.body.get("1.0", "end-1c"),
            "html": self.html_var.get(),
            "delay_seconds": float(self.vars["delay_seconds"].get()),
        }

    def save_config(self):
        try:
            config = self.current_config()
            config["password_encrypted"] = protect_password(self.vars["password"].get())
            CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
            self.status.set("Config e password cifrata salvate.")
        except (ValueError, OSError) as error:
            messagebox.showerror("Config non valida", str(error))

    def open_list(self):
        path = filedialog.askopenfilename(filetypes=[("Markdown o testo", "*.md *.txt"), ("Tutti", "*.*")])
        if not path:
            return
        try:
            self.contacts = parse_contacts(Path(path).read_text(encoding="utf-8-sig"))
        except OSError as error:
            messagebox.showerror("Errore lettura", str(error))
            return
        self.table.delete(*self.table.get_children())
        for contact in self.contacts:
            self.table.insert("", "end", values=(contact["name"], contact["zone"], contact["email"]))
        self.status.set(f"{len(self.contacts)} contatti validi caricati.")

    def selected_contact(self):
        selection = self.table.selection()
        index = self.table.index(selection[0]) if selection else 0
        return self.contacts[index] if self.contacts else None

    def preview(self):
        contact = self.selected_contact()
        if not contact:
            messagebox.showinfo("Anteprima", "Carica prima una lista.")
            return
        try:
            config = self.current_config()
        except ValueError as error:
            messagebox.showerror("Config non valida", str(error))
            return
        messagebox.showinfo(
            "Anteprima",
            f"A: {contact['email']}\nOggetto: {render(config['subject'], contact)}\n"
            f"Modalità: {'HTML' if config['html'] else 'testo'}\n\n"
            f"{html_to_text(render(normalize_html(config['body']), contact)) if config['html'] else render(config['body'], contact)}",
        )

    def test_connection(self):
        try:
            config = self.current_config()
        except ValueError as error:
            messagebox.showerror("Config non valida", str(error))
            return
        self._start_worker(self._test_connection, config, self.vars["password"].get())

    def _test_connection(self, config, password):
        with smtp_connect(config, password):
            pass
        self.after(0, lambda: messagebox.showinfo("SMTP", "Collegamento riuscito."))

    def send_all(self):
        if not self.contacts:
            messagebox.showinfo("Invio", "Carica prima una lista.")
            return
        if not messagebox.askyesno("Conferma invio", f"Inviare {len(self.contacts)} email reali?"):
            return
        try:
            config = self.current_config()
        except ValueError as error:
            messagebox.showerror("Config non valida", str(error))
            return
        self._start_worker(self._send_all, config, self.vars["password"].get())

    def _send_all(self, config, password):
        sender = config["email"]
        display_sender = f"{config['from_name']} <{sender}>" if config["from_name"] else sender
        sent = 0
        with smtp_connect(config, password) as server:
            for contact in self.contacts:
                message = EmailMessage()
                message["From"] = display_sender
                message["To"] = contact["email"]
                message["Subject"] = render(config["subject"], contact)
                body = render(config["body"], contact)
                if config["html"]:
                    html_body = normalize_html(body)
                    message.set_content(html_to_text(html_body))
                    message.add_alternative(html_body, subtype="html")
                else:
                    message.set_content(body)
                server.send_message(message)
                sent += 1
                self.after(0, self.status.set, f"Inviate {sent}/{len(self.contacts)}")
                if sent < len(self.contacts):
                    time.sleep(max(0, config["delay_seconds"]))
        self.after(0, lambda: messagebox.showinfo("Invio", f"Completato: {sent} email."))

    def _start_worker(self, action, config, password):
        if not password:
            messagebox.showerror("Password mancante", "Inserisci password app SMTP.")
            return
        self.send_button.state(["disabled"])

        def run():
            try:
                action(config, password)
            except Exception as error:
                self.after(0, lambda: messagebox.showerror("Errore", str(error)))
            finally:
                self.after(0, lambda: self.send_button.state(["!disabled"]))

        threading.Thread(target=run, daemon=True).start()


def self_test():
    sample = """| # | Attività | Zona | Situazione | Email |
| -- | -- | -- | -- | -- |
| 1 | **Officina Uno** | Dalmine | Buon target | **[ciao@example.com](mailto:ciao@example.com)** |
| 2 | Senza mail | Roma | no | Non trovata |
"""
    contacts = parse_contacts(sample)
    assert contacts == [{"name": "Officina Uno", "zone": "Dalmine", "situation": "Buon target", "email": "ciao@example.com"}]
    assert render("Ciao $name$ da $zone$", contacts[0]) == "Ciao Officina Uno da Dalmine"
    short = """| #NomeEmail | | |
| --- | --- | --- |
| 1 | Federico | **fedecoter1907\\@gmail.com** |
"""
    assert parse_contacts(short)[0] == {
        "name": "Federico", "zone": "", "situation": "", "email": "fedecoter1907@gmail.com"
    }
    new = """| # | Nome | Email | Intro |
|---:|---|---|---|
| 1 | Maison Éclat | maison@example.com | Intro personalizzata. |
"""
    new_contact = parse_contacts(new)[0]
    assert new_contact == {
        "name": "Maison Éclat", "zone": "", "situation": "Intro personalizzata.",
        "email": "maison@example.com"
    }
    assert render("Ciao $name$. $intro$", new_contact) == "Ciao Maison Éclat. Intro personalizzata."
    pasted_html = r"\<div>&#x20;Ciao $name$\</div>" + "\n```"
    normalized = normalize_html(pasted_html)
    assert normalized == "<div> Ciao $name$</div>"
    assert html_to_text(render(normalized, contacts[0])) == "Ciao Officina Uno"
    print("OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    self_test() if args.self_test else App().mainloop()
