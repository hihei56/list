#!/usr/bin/env python3

import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import threading
import os
import sys
from pathlib import Path

# バックエンドをインポート
from spotify2ytmusic.backend import (
    get_ytmusic,
    check_and_setup_auth,
    iter_spotify_liked_albums,
    iter_spotify_playlist,
    copy_playlist,
    copy_all_playlists,
    load_playlists_json,
    get_playlist_id_by_name,
)
from spotify2ytmusic.spotify_backup import spotify_backup


class SpotifyToYTMusicGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Spotify to YTMusic")
        self.root.geometry("800x600")
        
        # 認証チェック
        if not check_and_setup_auth():
            messagebox.showerror(
                "認証エラー",
                "YouTube Music 認証ファイルが見つかりません。\n\n"
                "以下のコマンドを実行してセットアップしてください:\n\n"
                "python spotify2ytmusic/ytmusic_setup.py"
            )
            self.root.quit()
            return
        
        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        # タブ1: Spotify バックアップ
        self.backup_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.backup_frame, text="Spotify Backup")
        self.create_backup_tab()
        
        # タブ2: Liked Songs をインポート
        self.import_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.import_frame, text="Import Liked Songs")
        self.create_import_tab()
        
        # タブ3: プレイリスト一覧
        self.list_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.list_frame, text="List Playlists")
        self.create_list_tab()
        
        # タブ4: 全プレイリストをコピー
        self.copy_all_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.copy_all_frame, text="Copy All Playlists")
        self.create_copy_all_tab()
        
        # タブ5: 特定プレイリストをコピー
        self.copy_one_frame = ttk.Frame(self.notebook)
        self.notebook.add(self.copy_one_frame, text="Copy Specific Playlist")
        self.create_copy_one_tab()
    
    def create_backup_tab(self):
        """Spotify バックアップタブ"""
        frame = ttk.Frame(self.backup_frame, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        
        ttk.Label(frame, text="Spotify プレイリストをバックアップ", font=("Arial", 12, "bold")).pack()
        ttk.Label(frame, text="playlists.json にエクスポートします").pack()
        
        def backup_worker():
            try:
                spotify_backup()
                messagebox.showinfo("成功", "Spotify バックアップが完了しました")
            except Exception as e:
                messagebox.showerror("エラー", f"バックアップに失敗しました:\n{e}")
        
        def run_backup():
            thread = threading.Thread(target=backup_worker, daemon=True)
            thread.start()
        
        ttk.Button(frame, text="バックアップ", command=run_backup).pack(pady=20)
    
    def create_import_tab(self):
        """Liked Songs インポートタブ"""
        frame = ttk.Frame(self.import_frame, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        
        ttk.Label(frame, text="Spotify の Liked Songs を YouTube Music にインポート", font=("Arial", 12, "bold")).pack()
        
        def import_worker():
            try:
                yt = get_ytmusic()
                from spotify2ytmusic.backend import copier
                copier(iter_spotify_playlist(None), None, yt=yt)
                messagebox.showinfo("成功", "インポート完了しました")
            except Exception as e:
                messagebox.showerror("エラー", f"インポートに失敗しました:\n{e}")
        
        def run_import():
            thread = threading.Thread(target=import_worker, daemon=True)
            thread.start()
        
        ttk.Button(frame, text="インポート", command=run_import).pack(pady=20)
    
    def create_list_tab(self):
        """プレイリスト一覧タブ"""
        frame = ttk.Frame(self.list_frame, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        
        ttk.Label(frame, text="プレイリスト一覧", font=("Arial", 12, "bold")).pack()
        
        self.list_text = scrolledtext.ScrolledText(frame, height=20, width=80)
        self.list_text.pack(fill=tk.BOTH, expand=True, pady=10)
        
        def list_worker():
            try:
                yt = get_ytmusic()
                spotify_pls = load_playlists_json()
                yt_pls = yt.get_library_playlists()
                
                self.list_text.delete(1.0, tk.END)
                
                self.list_text.insert(tk.END, "=== SPOTIFY PLAYLISTS ===\n")
                for pl in spotify_pls["playlists"]:
                    self.list_text.insert(tk.END, f"{pl['id']}: {pl['name']}\n")
                
                self.list_text.insert(tk.END, "\n=== YOUTUBE MUSIC PLAYLISTS ===\n")
                for pl in yt_pls:
                    self.list_text.insert(tk.END, f"{pl['playlistId']}: {pl['title']}\n")
            except Exception as e:
                self.list_text.insert(tk.END, f"エラー: {e}")
        
        def run_list():
            thread = threading.Thread(target=list_worker, daemon=True)
            thread.start()
        
        ttk.Button(frame, text="一覧を表示", command=run_list).pack(pady=10)
    
    def create_copy_all_tab(self):
        """全プレイリストコピータブ"""
        frame = ttk.Frame(self.copy_all_frame, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        
        ttk.Label(frame, text="全 Spotify プレイリストを YouTube Music にコピー", font=("Arial", 12, "bold")).pack()
        
        def copy_worker():
            try:
                copy_all_playlists()
                messagebox.showinfo("成功", "全プレイリストのコピーが完了しました")
            except Exception as e:
                messagebox.showerror("エラー", f"コピーに失敗しました:\n{e}")
        
        def run_copy():
            thread = threading.Thread(target=copy_worker, daemon=True)
            thread.start()
        
        ttk.Button(frame, text="コピー開始", command=run_copy).pack(pady=20)
    
    def create_copy_one_tab(self):
        """特定プレイリストコピータブ"""
        frame = ttk.Frame(self.copy_one_frame, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        
        ttk.Label(frame, text="特定プレイリストをコピー", font=("Arial", 12, "bold")).pack()
        
        ttk.Label(frame, text="Spotify プレイリスト ID:").pack()
        spotify_id_entry = ttk.Entry(frame, width=50)
        spotify_id_entry.pack(pady=5)
        
        ttk.Label(frame, text="YouTube Music プレイリスト ID または +プレイリスト名:").pack()
        ytmusic_id_entry = ttk.Entry(frame, width=50)
        ytmusic_id_entry.pack(pady=5)
        
        def copy_worker():
            try:
                spotify_id = spotify_id_entry.get()
                ytmusic_id = ytmusic_id_entry.get()
                copy_playlist(spotify_id, ytmusic_id)
                messagebox.showinfo("成功", "プレイリストのコピーが完了しました")
            except Exception as e:
                messagebox.showerror("エラー", f"コピーに失敗しました:\n{e}")
        
        def run_copy():
            thread = threading.Thread(target=copy_worker, daemon=True)
            thread.start()
        
        ttk.Button(frame, text="コピー", command=run_copy).pack(pady=20)


def main():
    root = tk.Tk()
    gui = SpotifyToYTMusicGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
