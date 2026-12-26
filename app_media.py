"""Video and music playback: methods of App, moved out of display_control.py.

Names such as tk or BG come from display_control (see app_parts.py)."""


class MediaPages:
    def set_media_extra(self, extra):
        self.media_extra = max(0, min(80, int(extra)))
        self.media_seek.config(height=26 + self.media_extra // 2)
        for button in self.media_buttons.pack_slaves():
            button.pack_configure(ipady=self.media_extra // 2)

    # ---------- media ----------
    def show_media(self, mon):
        path = self.pick_file(f"Choose a file for {self.display_name(mon)}",
                              ("video", "audio", "image"), "media_folder", "last_media_dir")
        if not path:
            return
        self.media_queue = None
        self.play_media(mon, path, self.settings.kind_of(path))

    def play_media(self, mon, path, kind):
        """Send one file to a screen. True if it is now showing."""
        import sys
        import media_library
        # One media item at a time: stop media on any other display first.
        for idx, w in list(self.windows.items()):
            if w.mode == "media" and idx != mon.idx:
                self.close_display(idx)
        self.show(mon, "media", (path, kind))
        w = self.windows.get(mon.idx)
        if not w or w.mode != "media":
            return False
        if w.media_error:
            messagebox.showwarning(
                "Could not play file",
                f"{os.path.basename(path)}\n\n{w.media_error}\n\n"
                "Neither Windows' built-in player nor the FFmpeg player could open this file. "
                "Check that the file is not damaged, or convert it to .mp4 (H.264).")
            return False
        if w.player:
            w.player.set_volume(self.media_vol_var.get(), self.media_mute_var.get())
            if self.settings.get("media_autoplay"):
                w.player.play()
            else:
                w.player.seek_start()
        media_library.get_library(self, sys.modules[type(self).__module__]).mark_used(path)
        return True

    def open_media_library(self, mon=None):
        import sys
        import media_library
        media_library.open_library(self, sys.modules[type(self).__module__], mon)

    def media_auto_next(self, w):
        """Playlist auto-play: move on when a video or song ends, or a picture has had its time."""
        run = getattr(self, "media_queue", None)
        if not run or not self.media_lib.auto_next:
            return False
        if w and w.player:
            due = w.player.ended() and not self.media_loop_var.get()
        else:
            import media_library
            due = bool(w) and w.arg[1] == "image" and time.time() - run["since"] >= media_library.IMAGE_SECONDS
        if not due:
            return False
        import sys
        import media_library
        return media_library.advance(self, sys.modules[type(self).__module__], w)

    def active_media(self):
        for w in self.windows.values():
            if w.mode == "media" and w.exists():
                return w
        return None

    def build_media_card(self, parent):
        box = self.card(parent, fill="x", padx=16, pady=(0, 14))
        head = self.section_head(box, "Media")
        self.media_status = tk.Label(head, text="Nothing playing – use the Media button on a display.",
                                     bg=PANEL, fg=MUTED, anchor="w", justify="left", font=(UI_FONT, 10),
                                     width=1, cursor="fleur")
        self.media_status.pack(side="left", padx=12, fill="x", expand=True)
        # Bind after the status label is added. Tk events do not bubble from child
        # widgets to the header, so the old order made most of the Media header
        # appear draggable while actually ignoring the pointer on its text area.
        self.bind_section_drag("media", head)
        self.btn(head, "☰  Media Library", self.open_media_library, small=True).pack(
            side="right", padx=8, before=self.media_status)

        srow = tk.Frame(box, bg=CARD)
        srow.pack(fill="x", padx=16, pady=(14, 0))
        self.media_cur = tk.Label(srow, text="0:00", width=7, anchor="w", bg=CARD, fg=ACCENT_TXT,
                                  font=(UI_FONT, 11, "bold"))
        self.media_cur.pack(side="left")
        self.media_seek = SeekBar(srow, on_change=self.media_seek_preview, on_commit=self.media_seek_to)
        self.media_seek.pack(side="left", fill="x", expand=True, padx=8)
        self.media_seek.set_enabled(False)
        self.media_total = tk.Label(srow, text="0:00", width=7, anchor="e", bg=CARD, fg=MUTED, font=(UI_FONT, 11))
        self.media_total.pack(side="left")

        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=16, pady=(10, 16))
        options = tk.Frame(row, bg=CARD)
        for text, var in (("Loop", self.media_loop_var), ("Mute", self.media_mute_var)):
            self.switch(options, text, var, self.media_options_changed).pack(side="left", padx=(0, 18))
        crow = self.media_buttons = tk.Frame(row, bg=CARD)
        self.btn(crow, "↺  Restart", self.media_restart)
        self.btn(crow, "«  10s", lambda: self.media_skip(-10))
        self.media_play_btn = self.btn(crow, "►  Play", self.media_toggle, primary=True, width=12)
        self.btn(crow, "10s  »", lambda: self.media_skip(10))
        self.btn(crow, "■  Stop", self.media_stop)
        flow(crow, crow.winfo_children())
        volume = tk.Frame(row, bg=CARD)
        tk.Label(volume, text="Volume", bg=CARD, fg=MUTED).pack(side="left", padx=(0, 8))
        self.media_vol_lbl = tk.Label(volume, text=f"{self.media_vol_var.get()}%", width=5, anchor="e",
                                      bg=CARD, fg=FG, font=(UI_FONT, 10))
        self.media_vol_lbl.pack(side="right")
        self.media_vol_bar = SeekBar(volume, on_change=self.media_volume_dragged,
                                     on_commit=lambda v: self.media_options_changed(), height=22, width=170)
        self.media_vol_bar.value = self.media_vol_var.get() / 100.0
        self.media_vol_bar.pack(side="left", fill="x", expand=True)

        def arrange(wide):
            small = not wide and 1 < row.winfo_width() < 520
            crow.grid(row=0, column=1 if wide else 0, columnspan=1 if wide else 2, sticky="ew")
            options.grid(row=0 if wide else 1, column=0, sticky="w", pady=(0 if wide else 10, 0))
            volume.grid(row=0 if wide else 1, column=2 if wide else 1, sticky="e", pady=(0 if wide else 10, 0))
            row.columnconfigure(0, weight=1, uniform="side" if wide else "")
            row.columnconfigure(1, weight=0 if wide else 1)
            row.columnconfigure(2, weight=1 if wide else 0, uniform="side" if wide else "")
            if small:                      # phone width: volume gets its own line
                volume.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        arrange(True)
        self.arrange_media = arrange
        row.bind("<Configure>", lambda e: arrange(not self.wide and e.width >= 1080))

    def media_volume_dragged(self, fraction):
        self.media_vol_var.set(int(round(fraction * 100)))
        self.media_vol_lbl.config(text=f"{self.media_vol_var.get()}%")
        self.media_volume_live()

    def media_seek_preview(self, fraction):
        w = self.active_media()
        if w and w.player:
            self.cfg(self.media_cur, text=fmt_ms(fraction * w.player.length()))

    def media_seek_to(self, fraction):
        w = self.active_media()
        if w and w.player:
            w.player.seek_to(int(fraction * w.player.length()))
            self._seek_hold_until = time.time() + 0.7

    def media_skip(self, seconds):
        w = self.active_media()
        if w and w.player:
            w.player.seek_relative(seconds * 1000)
            self._seek_hold_until = time.time() + 0.7

    def media_volume_live(self):
        w = self.active_media()
        if w and w.player:
            w.player.set_volume(self.media_vol_var.get(), self.media_mute_var.get())

    def media_options_changed(self):
        self.settings.set("media_loop", bool(self.media_loop_var.get()))
        self.settings.set("media_muted", bool(self.media_mute_var.get()))
        self.settings.set("media_volume", int(self.media_vol_var.get()))
        self.settings.save()
        self.media_volume_live()
        w = self.active_media()
        if w and w.player:
            w.player.loop = bool(self.media_loop_var.get())

    def media_toggle(self):
        w = self.active_media()
        if not w or not w.player:
            return
        p = w.player
        if not p.started or p.ended():
            p.restart() if p.started else p.play()
        elif p.paused:
            p.resume()
        else:
            p.pause()

    def media_restart(self):
        w = self.active_media()
        if w and w.player:
            w.player.restart()

    def media_stop(self):
        w = self.active_media()
        if w and w.player:
            w.player.rewind_and_stop()

    def media_loop(self):
        try:
            w = self.active_media()
            seek, cur, total = self.media_seek, self.media_cur, self.media_total
            if self.media_auto_next(w):
                return
            if not w:
                self.cfg(self.media_status, text="Nothing playing – use the Media button on a display.", fg=MUTED)
                self.cfg(self.media_play_btn, text="►  Play")
                seek.set_enabled(False)
                seek.set(0)
                self.cfg(cur, text="0:00")
                self.cfg(total, text="0:00")
            elif not w.player:
                what = "Showing image" if w.arg[1] == "image" else "Could not play"
                self.cfg(self.media_status, text=f"{what}: {os.path.basename(w.arg[0])} on {self.display_name(w.mon)}",
                                         fg=MUTED if w.arg[1] == "image" else BAD)
                self.cfg(self.media_play_btn, text="►  Play")
                seek.set_enabled(False)
                seek.set(0)
                self.cfg(cur, text="0:00")
                self.cfg(total, text="0:00")
            else:
                p = w.player
                if p.ended():
                    if self.media_loop_var.get():
                        p.restart()
                    else:
                        p.rewind_and_stop()
                if not p.started:
                    state, label = "Ready", "►  Play"
                elif p.paused:
                    state, label = "Paused", "►  Resume"
                else:
                    state, label = "Playing", "❚❚  Pause"
                self.cfg(self.media_status,
                    text=f"{state}: {os.path.basename(p.path)} on {self.display_name(w.mon)}", fg=GOOD if state == "Playing" else MUTED)
                self.cfg(self.media_play_btn, text=label)
                length = p.length()
                seek.set_enabled(length > 0)
                if not seek.dragging and time.time() >= self._seek_hold_until:
                    pos = p.position()
                    seek.set(pos / length if length else 0)
                    self.cfg(cur, text=fmt_ms(pos))
                self.cfg(total, text=fmt_ms(length))
        except Exception as e:
            print("media loop:", e)
        finally:
            self.root.after(300, self.media_loop)
