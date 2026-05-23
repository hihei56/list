#!/usr/bin/env python3

import os
import sys
import threading
import json
import webbrowser
import http.server
import urllib.parse
import urllib.request
import secrets
import tkinter as tk
from tkinter import ttk, messagebox

from . import cli
from . import backend
from . import spotify_backup
from typing import Callable


OAUTH_FILE = "oauth.json"
REDIRECT_PORT = 8080
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}"
SCOPE = "https://www.googleapis.com/auth/youtube"
SETTINGS_FILE = "settings.json"


def create_label(parent: tk.Frame, text: str, **kwargs) -> tk.Label:
    return tk.Label(
        parent,
        text=text,
        font=("Helvetica", 14),
        background="#26242f",
        foreground="white",
        **kwargs,
    )


def create_button(parent: tk.Frame, text: str, **kwargs) -> tk.Button:
    return tk.Button(
        parent,
        text=text,
        font=("Helvetica", 14),
        background="#696969",
        foreground="white",
        border=1,
        **kwargs,
    )


def create_entry(parent: tk.Frame, show: str = "", **kwargs) -> tk.Entry:
    return tk.Entry(
        parent,
        font=("Helvetica", 13),
        background="#3a3a4a",
        foreground="white",
        insertbackground="white",
        relief=tk.FLAT,
        show=show,
        **kwargs,
    )


# ─────────────────────────────────────────────
#  OAuth ヘルパー（ytmusicapi の壊れた oauth コマンドを使わない）
# ─────────────────────────────────────────────

class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        self.server.auth_code = params.get("code", [None])[0]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write("<h2>認証完了！このタブを閉じてください。</h2>".encode("utf-8"))

    def log_message(self, format, *args):
        pass


def _do_oauth(client_id: str, client_secret: str, on_print: Callable[[str], None]) -> bool:
    """
    ブラウザを開いてOAuth認証を行い oauth.json を保存する。
    成功したら True を返す。
    on_print はログ出力用コールバック。
    """
    state = secrets.token_urlsafe(16)
    params = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    })
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{params}"

    try:
        server = http.server.HTTPServer(("localhost", REDIRECT_PORT), _CallbackHandler)
        server.auth_code = None
    except OSError:
        on_print(f"ERROR: ポート {REDIRECT_PORT} が使用中です。他のアプリを閉じてから再試行してください。\n")
        return False

    on_print("ブラウザでGoogleログインページを開いています...\n")
    webbrowser.open(auth_url)
    on_print(f"もし開かない場合: {auth_url}\n")

    # コールバック待機（タイムアウト60秒）
    server.timeout = 60
    server.handle_request()

    code = server.auth_code
    if not code:
        on_print("ERROR: 認証コードの取得に失敗しました（タイムアウトまたはキャンセル）。\n")
        return False

    on_print("トークンを取得中...\n")
    try:
        data = urllib.parse.urlencode({
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        }).encode()
        req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req) as res:
            tokens = json.load(res)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        on_print(f"ERROR: トークン取得失敗 HTTP {e.code}: {body}\n")
        on_print("クライアントIDまたはシークレットが間違っている可能性があります。\n")
        return False

    # ytmusicapi 1.x: oauth.json にはトークン情報のみ保存
    oauth_data = {
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token", ""),
        "token_type": tokens.get("token_type", "Bearer"),
        "expires_in": tokens.get("expires_in", 3600),
        "expires_at": 0,
        "scope": tokens.get("scope", SCOPE),
    }
    with open(OAUTH_FILE, "w") as f:
        json.dump(oauth_data, f, indent=2)

    # client_id/secret を credentials.json に分けて保存
    with open("credentials.json", "w") as f:
        json.dump({"client_id": client_id, "client_secret": client_secret}, f, indent=2)

    on_print(f"認証情報を {OAUTH_FILE} に保存しました！\n")

    # 動作確認
    try:
        from ytmusicapi import YTMusic, OAuthCredentials
        with open("credentials.json", "r") as f:
            creds = json.load(f)
        oauth_credentials = OAuthCredentials(
            client_id=creds["client_id"],
            client_secret=creds["client_secret"],
        )
        YTMusic(auth=OAUTH_FILE, oauth_credentials=oauth_credentials)
        on_print("YouTube Music への接続確認OK！\n")
    except Exception as e:
        on_print(f"WARNING: 接続確認に失敗しました: {e}\n")

    return True


# ─────────────────────────────────────────────
#  メインウィンドウ
# ─────────────────────────────────────────────

class Window:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Spotify to YT Music")
        self.root.geometry("1280x720")
        self.root.config(background="#26242f")

        style = ttk.Style()
        style.theme_use("default")
        style.configure("TNotebook.Tab", background="#121212", foreground="white")
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#26242f")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure("TFrame", background="#26242f")
        style.configure("TNotebook", background="#121212")

        sys.stdout.write = self.redirector

        self.root.after(1, lambda: self.yt_login(auto=True))
        self.root.after(1, lambda: self.load_write_settings(0))

        self.paned_window = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        self.paned_window.pack(fill=tk.BOTH, expand=1)

        self.tab_frame = ttk.Frame(self.paned_window)
        self.paned_window.add(self.tab_frame, weight=2)

        self.tabControl = ttk.Notebook(self.tab_frame)
        self.tabControl.pack(fill=tk.BOTH, expand=1)

        self.tab1 = ttk.Frame(self.tabControl)
        self.tab2 = ttk.Frame(self.tabControl)
        self.tab3 = ttk.Frame(self.tabControl)
        self.tab4 = ttk.Frame(self.tabControl)
        self.tab5 = ttk.Frame(self.tabControl)
        self.tab6 = ttk.Frame(self.tabControl)
        self.tab7 = ttk.Frame(self.tabControl)

        self.tabControl.add(self.tab1, text="Login to YT Music")
        self.tabControl.add(self.tab2, text="Spotify backup")
        self.tabControl.add(self.tab3, text="Load liked songs")
        self.tabControl.add(self.tab4, text="List playlists")
        self.tabControl.add(self.tab5, text="Copy all playlists")
        self.tabControl.add(self.tab6, text="Copy a specific playlist")
        self.tabControl.add(self.tab7, text="Settings")

        self.log_frame = ttk.Frame(self.paned_window)
        self.paned_window.add(self.log_frame, weight=1)

        self.logs = tk.Text(self.log_frame, font=("Helvetica", 14))
        self.logs.pack(fill=tk.BOTH, expand=1)
        self.logs.config(background="#26242f", foreground="white")

        self._build_tab1()
        self._build_tab2()
        self._build_tab3()
        self._build_tab4()
        self._build_tab5()
        self._build_tab6()
        self._build_tab7()

    # ── tab1: ログイン ──────────────────────────
    def _build_tab1(self):
        tk.Label(
            self.tab1,
            text="YouTube Music ログイン",
            font=("Helvetica", 18, "bold"),
            background="#26242f",
            foreground="white",
        ).pack(pady=(30, 5))

        # ログイン済みステータス表示
        self.login_status_var = tk.StringVar(value="")
        tk.Label(
            self.tab1,
            textvariable=self.login_status_var,
            font=("Helvetica", 12),
            background="#26242f",
            foreground="#aaffaa",
        ).pack(pady=(0, 15))

        # oauth.json が既にある場合は再ログインボタンだけ表示
        frame = tk.Frame(self.tab1, background="#26242f")
        frame.pack(fill=tk.X, padx=100)

        create_label(frame, text="Google Cloud Console のクライアントID:").pack(anchor=tk.W, pady=(10, 2))
        self.entry_client_id = create_entry(frame, width=70)
        self.entry_client_id.pack(fill=tk.X, pady=(0, 8))

        create_label(frame, text="クライアントシークレット:").pack(anchor=tk.W, pady=(0, 2))
        self.entry_client_secret = create_entry(frame, show="*", width=70)
        self.entry_client_secret.pack(fill=tk.X, pady=(0, 4))

        # 保存チェックボックス
        self.var_save_creds = tk.BooleanVar(value=True)
        tk.Checkbutton(
            frame,
            text="次回から自動ログイン（入力内容を settings.json に保存）",
            variable=self.var_save_creds,
            background="#26242f",
            foreground="white",
            selectcolor="#3a3a4a",
            activebackground="#26242f",
            activeforeground="white",
        ).pack(anchor=tk.W, pady=(0, 12))

        create_button(frame, text="ブラウザでログイン", command=self.yt_login).pack(pady=6)

        tk.Label(
            self.tab1,
            text="※ Google Cloud Console で YouTube Data API v3 を有効にしてOAuthクライアントID（デスクトップアプリ）を作成してください",
            font=("Helvetica", 10),
            background="#26242f",
            foreground="#aaaaaa",
            wraplength=900,
        ).pack(pady=(20, 0))

        # 設定から認証情報を読み込んでEntryに反映
        self._load_credentials_to_entry()

    def _load_credentials_to_entry(self):
        """settings.json に保存済みの認証情報をEntryに反映する"""
        try:
            if os.path.exists(SETTINGS_FILE):
                with open(SETTINGS_FILE, "r") as f:
                    s = json.load(f)
                cid = s.get("client_id", "")
                csec = s.get("client_secret", "")
                if cid:
                    self.entry_client_id.insert(0, cid)
                if csec:
                    self.entry_client_secret.insert(0, csec)
        except Exception:
            pass

    # ── tab2〜6: 既存タブ ────────────────────────
    def _build_tab2(self):
        create_label(self.tab2, text="First, you need to backup your spotify playlists").pack(anchor=tk.CENTER, expand=True)
        create_button(
            self.tab2,
            text="Backup",
            command=lambda: self.call_func(func=spotify_backup.main, args=(), next_tab=self.tab3),
        ).pack(anchor=tk.CENTER, expand=True)

    def _build_tab3(self):
        create_label(self.tab3, text="Now, you can load your liked songs.").pack(anchor=tk.CENTER, expand=True)
        create_button(
            self.tab3,
            text="Load",
            command=lambda: self.call_func(
                func=backend.copier,
                args=(backend.iter_spotify_playlist(), None, False, 0.1, self.var_algo.get()),
                next_tab=self.tab4,
            ),
        ).pack(anchor=tk.CENTER, expand=True)

    def _build_tab4(self):
        create_label(self.tab4, text="Here, you can get a list of your playlists, with their ID.").pack(anchor=tk.CENTER, expand=True)
        create_button(
            self.tab4,
            text="List",
            command=lambda: self.call_func(func=cli.list_playlists, args=(), next_tab=self.tab5),
        ).pack(anchor=tk.CENTER, expand=True)

    def _build_tab5(self):
        create_label(
            self.tab5,
            text="Here, you can copy all your playlists from Spotify to YT Music.\nPlease note that this step can take a long time since songs are added one by one.",
        ).pack(anchor=tk.CENTER, expand=True)
        create_button(
            self.tab5,
            text="Copy",
            command=lambda: self.call_func(
                func=backend.copy_all_playlists,
                args=(0.1, False, "utf-8", self.var_algo.get()),
                next_tab=self.tab6,
            ),
        ).pack(anchor=tk.CENTER, expand=True)

    def _build_tab6(self):
        create_label(self.tab6, text="Here, you can copy a specific playlist from Spotify to YT Music.").pack(anchor=tk.CENTER, expand=True)
        create_label(self.tab6, text="Spotify playlist ID:").pack(anchor=tk.CENTER, expand=True)
        self.spotify_playlist_id = tk.Entry(self.tab6)
        self.spotify_playlist_id.pack(anchor=tk.CENTER, expand=True)
        create_label(self.tab6, text="YT Music playlist ID:").pack(anchor=tk.CENTER, expand=True)
        self.yt_playlist_id = tk.Entry(self.tab6)
        self.yt_playlist_id.pack(anchor=tk.CENTER, expand=True)
        create_button(
            self.tab6,
            text="Copy",
            command=lambda: self.call_func(
                func=backend.copy_playlist,
                args=(
                    self.spotify_playlist_id.get(),
                    self.yt_playlist_id.get(),
                    "utf-8",
                    False,
                    0.1,
                    self.var_algo.get(),
                ),
                next_tab=self.tab6,
            ),
        ).pack(anchor=tk.CENTER, expand=True)

    def _build_tab7(self):
        self.var_scroll = tk.BooleanVar()
        auto_scroll = tk.Checkbutton(
            self.tab7,
            text="Auto scroll",
            variable=self.var_scroll,
            command=lambda: self.load_write_settings(1),
            background="#696969",
            foreground="#ffffff",
            selectcolor="#26242f",
            border=1,
        )
        auto_scroll.pack(anchor=tk.CENTER, expand=True)
        auto_scroll.select()

        self.var_algo = tk.IntVar()
        self.var_algo.set(0)

        self.algo_label = create_label(self.tab7, text="Algorithm: ")
        self.algo_label.pack(anchor=tk.CENTER, expand=True)

        menu_algo = tk.OptionMenu(
            self.tab7,
            self.var_algo,
            0,
            *[1, 2],
            command=lambda x: self.load_write_settings(1),
        )
        menu_algo.pack(anchor=tk.CENTER, expand=True)
        menu_algo.config(background="#696969", foreground="#ffffff", border=1)

    # ── ヘルパーメソッド ─────────────────────────
    def redirector(self, input_str="") -> None:
        self.logs.config(state=tk.NORMAL)
        self.logs.insert(tk.END, input_str)
        self.logs.config(state=tk.DISABLED)
        if self.var_scroll.get():
            self.logs.see(tk.END)

    def call_func(self, func: Callable, args: tuple, next_tab: ttk.Frame) -> None:
        th = threading.Thread(target=func, args=args)
        th.start()
        while th.is_alive():
            self.root.update()
        self.tabControl.select(next_tab)
        print()

    def yt_login(self, auto=False) -> None:
        """
        ログイン処理。
        auto=True のときは oauth.json があれば自動ログイン、なければスキップ。
        auto=False のときは入力欄のIDとシークレットでOAuth認証を行う。
        """
        def run_in_thread():
            # ── 自動ログイン（起動時）
            if auto:
                if os.path.exists(OAUTH_FILE):
                    print("認証ファイルを検出、自動ログインしました\n")
                    self.login_status_var.set("✅ ログイン済み")
                    self.tabControl.select(self.tab2)
                else:
                    print("認証ファイルが見つかりません。「Login to YT Music」タブでログインしてください。\n")
                    self.login_status_var.set("⚠️ 未ログイン")
                return

            # ── 手動ログイン
            client_id = self.entry_client_id.get().strip()
            client_secret = self.entry_client_secret.get().strip()

            if not client_id or not client_secret:
                messagebox.showerror("入力エラー", "クライアントIDとシークレットを入力してください。")
                return

            # 認証情報を settings.json に保存
            if self.var_save_creds.get():
                self._save_credentials(client_id, client_secret)

            print("OAuth認証を開始します...\n")
            success = _do_oauth(client_id, client_secret, on_print=print)

            if success:
                self.login_status_var.set("✅ ログイン済み")
                print("ログイン完了！\n")
                self.tabControl.select(self.tab2)
            else:
                self.login_status_var.set("❌ ログイン失敗")
                messagebox.showerror("ログイン失敗", "認証に失敗しました。ログを確認してください。")

        th = threading.Thread(target=run_in_thread)
        th.start()

    def _save_credentials(self, client_id: str, client_secret: str):
        """クライアントIDとシークレットを settings.json に保存する"""
        try:
            settings = {}
            if os.path.exists(SETTINGS_FILE):
                with open(SETTINGS_FILE, "r") as f:
                    try:
                        settings = json.load(f)
                    except Exception:
                        pass
            settings["client_id"] = client_id
            settings["client_secret"] = client_secret
            with open(SETTINGS_FILE, "w") as f:
                json.dump(settings, f, indent=2)
        except Exception as e:
            print(f"WARNING: 認証情報の保存に失敗しました: {e}\n")

    def load_write_settings(self, action: int) -> None:
        texts = {0: "Exact match", 1: "Fuzzy match", 2: "Fuzzy match with videos"}
        exist = True
        if action == 0:
            with open(SETTINGS_FILE, "a+"):
                pass
            with open(SETTINGS_FILE, "r+") as f:
                value = f.read()
                if value == "":
                    exist = False
            if exist:
                with open(SETTINGS_FILE, "r+") as f:
                    settings = json.load(f)
                    self.var_scroll.set(settings.get("auto_scroll", True))
                    self.var_algo.set(settings.get("algo_number", 0))
        else:
            # 既存の設定を読んでからマージして書き込む（client_id等を消さない）
            settings = {}
            try:
                with open(SETTINGS_FILE, "r") as f:
                    settings = json.load(f)
            except Exception:
                pass
            settings["auto_scroll"] = self.var_scroll.get()
            settings["algo_number"] = self.var_algo.get()
            with open(SETTINGS_FILE, "w") as f:
                json.dump(settings, f, indent=2)

        self.algo_label.config(text=f"Algorithm: {texts[self.var_algo.get()]}")
        self.root.update()


def main() -> None:
    ui = Window()
    ui.root.mainloop()


if __name__ == "__main__":
    main()