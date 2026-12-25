"""Countdown timer: methods of App, moved out of display_control.py.

Names such as tk or BG come from display_control (see app_parts.py)."""


class TimerPages:
    def auto_timer_size(self):
        return max(36, min(130, int((self.side_width() if self.wide else self.page_width) / 7)))

    def set_timer_size(self, size):
        self.timer_size = None if size is None else max(30, min(300, int(size)))
        auto = self.auto_timer_size()
        self.digits.config(height=int((self.timer_size or auto) * 1.7))

    # ---------- timer ----------
    def timer_text(self):
        return fmt(self.end_at - time.time() if self.running else self.remaining)

    def refresh_timer_background_label(self):
        label = getattr(self, "timer_bg_label", None)
        if label is None:
            return
        path = self.settings.get("timer_bg_media")
        name = os.path.basename(path) if path and os.path.isfile(path) else "No background selected"
        try:
            label.configure(text=name)
        except tk.TclError:
            pass

    def browse_timer_background(self):
        current = self.settings.get("timer_bg_media")
        path = filedialog.askopenfilename(
            parent=self.root, title="Choose timer background",
            initialdir=os.path.dirname(current) if current and os.path.isfile(current) else None,
            filetypes=[
                ("Images and video backgrounds",
                 "*.jpg *.jpeg *.png *.bmp *.gif *.webp *.apng *.mp4 *.m4v *.mov *.wmv *.avi *.mpg *.mpeg *.mkv *.webm"),
                ("Still images", "*.jpg *.jpeg *.png *.bmp"),
                ("Animated images", "*.gif *.webp *.apng"),
                ("Videos", "*.mp4 *.m4v *.mov *.wmv *.avi *.mpg *.mpeg *.mkv *.webm"),
                ("All files", "*.*"),
            ])
        if path:
            self.settings.set("timer_bg_media", os.path.abspath(path))
            self.settings.save()
            self._timer_bg_path_last = None
            self.refresh_timer_background_label()
            self.draw_timer(self.digits)

    def clear_timer_background(self):
        self.settings.set("timer_bg_media", "")
        self.settings.save()
        self._timer_bg_path_last = None
        self.refresh_timer_background_label()
        self.draw_timer(self.digits)

    def draw_timer(self, face):
        left = self.end_at - time.time() if self.running else self.remaining
        color = TIMER_COLORS.get(self.settings.get("timer_color"), "#ffffff") or ACCENT_TXT
        if color == ACCENT_TXT and BG == THEMES["light"]["BG"]:
            color = "#8fb0ff"          # the light theme's accent text is too dark on black
        effect = self.settings.get("timer_overtime")
        text = self.timer_text()
        if self.done and effect == "Count up with + sign":
            text = "+" + fmt(max(0, int(-left)))

        path = self.settings.get("timer_bg_media")
        if path and not os.path.isfile(path):
            path = ""
        if path != self._timer_bg_path_last:
            # Force TimerFace to repaint its base when a background is changed or cleared.
            self._timer_bg_path_last = path
            face.key = None

        face.show(self.settings.get("timer_style"), text, left, self.total, color, self.done, time.time(), effect)

        # Each canvas gets its own decoder/request size. The dashboard preview
        # and external displays often have different resolutions, so they must
        # never overwrite one another's frame-size requests.
        owner_key = id(face)
        owner = self._timer_bg_owners.get(owner_key)
        if owner is None:
            owner = type("TimerBackgroundOwner", (), {})()
            self._timer_bg_owners[owner_key] = owner

        if path:
            cfg = {"bg_media": path, "brightness": 100, "contrast": 100, "saturation": 100,
                   "softness": 0, "effect_opacity": 100, "motion_speed": 100}
            w, h = max(1, face.winfo_width()), max(1, face.winfo_height())
            attr = f"_timer_bg_photo_{owner_key}"
            if draw_moving_background(owner, face, cfg, w, h, "#000000", attr):
                # Keep the animated image below the timer graphics.
                face.tag_lower("movingbg")
        else:
            face.delete("movingbg")
            source = getattr(owner, "_moving_bg", None)
            if source is not None:
                source.stop()
                owner._moving_bg = None

    def timer_loop(self):
        if self.running:
            self.remaining = self.end_at - time.time()
            if self.remaining <= 0 and not self.done:
                self.done = True
                self.beep()
        self.draw_timer(self.digits)
        for w in list(self.windows.values()):
            if w.mode == "timer" and w.exists():
                w.update()
        self.root.after(50, self.timer_loop)
