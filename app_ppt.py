"""PowerPoint remote and slide gallery: methods of App, moved out of display_control.py.

Names such as tk or BG come from display_control (see app_parts.py)."""


class PptPages:
    def watch_lyric_slides(self):
        """Keeps the All slides panel on the song and slide that are showing."""
        box = self.lyrics_slides
        if not box.winfo_exists():
            return
        live = next((d for d in self.windows.values() if d.mode == "lyrics"), None)
        index = self.selected_lyric_index()
        if live is not None:
            title, pages, page = "LIVE SLIDES", live.arg.get("pages", []), live.lyrics_page
        else:
            text = self.lyrics_songs[index].get("lyrics", "") if index is not None else ""
            pages = [x.strip() for x in re.split(r"\n\s*\n", text.strip()) if x.strip()]
            title, page = "SLIDES OF THE SELECTED SONG", None
        key = (title, tuple(pages), page, index)
        if key != self._lyrics_slides_key:
            self._lyrics_slides_key = key
            self.lyrics_slides_title.config(text=title)
            box.config(state="normal")
            box.delete("1.0", "end")
            for n, words in enumerate(pages):
                tag = f"slide{n}"
                box.insert("end", f"{n + 1}\n{words}\n", tag)
                box.insert("end", "\n")
                box.tag_config(tag, background=ACCENT if n == page else CARD,
                               foreground=ON_ACCENT if n == page else FG, spacing1=2, spacing3=2)
                box.tag_bind(tag, "<Button-1>", lambda e, n=n: self.jump_to_slide(n))
            box.config(state="disabled")
            if page is not None and pages:
                box.see(f"slide{page}.last")
                box.see(f"slide{page}.first")
        box.after(150, self.watch_lyric_slides)

    def jump_to_slide(self, page):
        if any(d.mode == "lyrics" for d in self.windows.values()):
            self.lyrics_step(page - self.lyrics_page)          # every lyrics screen and the stage move together
        elif self.selected_lyric_index() is not None:
            self.send_lyric_section_to_display(self.selected_lyric_index(), page)

    def stop_ppt(self):
        """Ask the controller thread to end the show and close PowerPoint (in the background)."""
        self.ppt_token += 1
        self.stop_exporter()
        ctl, self.ppt_ctl = self.ppt_ctl, None
        if ctl is not None:
            ctl.cmds.put(("end",))
        self.bar_status.config(text="")
        if self.ppt_remote is not None:
            try:
                if self.ppt_remote.winfo_exists():
                    self.ppt_remote.withdraw()
            except tk.TclError:
                self.ppt_remote = None
        return ctl

    def ppt_cmd(self, *cmd):
        if self.ppt_ctl is not None:
            self.ppt_ctl.cmds.put(cmd)

    def pump_ppt(self, token):
        ctl = self.ppt_ctl
        if token != self.ppt_token or ctl is None:
            return
        try:
            for _ in range(20):
                try:
                    ev = ctl.events.get_nowait()
                except queue.Empty:
                    break
                kind = ev[0]
                if kind == "started":
                    self.bar_status.config(text="")
                    self.open_powerpoint_remote(ev[1])
                elif kind == "state":
                    self.apply_ppt_state(ev[1], ev[2])
                elif kind == "note":
                    self.ppt_flash(ev[1])
                elif kind == "start_error":
                    stage, err = ev[1], ev[2]
                    mon = self.ppt_mon
                    self.stop_ppt()
                    messagebox.showerror(
                        "Could not start PowerPoint",
                        f"Failed while {stage}.\n\nFile: {self.ppt_path}\n"
                        + (f"Display: {self.display_name(mon)} (Display {mon.idx})\n\n" if mon else "\n")
                        + f"Error: {err}\n\nCheck that Microsoft PowerPoint is installed and activated, "
                        "and that the presentation file can be opened normally.")
                    return
                elif kind == "closed":
                    return
        except Exception as e:
            print("pump_ppt:", e)
        if token == self.ppt_token and self.ppt_ctl is ctl:
            self.root.after(80, lambda: self.pump_ppt(token))

    # ----- remote window -----
    def ppt_folder(self):
        return os.path.join(tempfile.gettempdir(), "DisplayControlPPT", str(self.ppt_token))

    def customize_ppt_remote_layout(self):
        """Let the operator choose a saved arrangement for the PowerPoint remote."""
        if not self.remote_alive():
            return
        dialog = tk.Toplevel(self.ppt_remote)
        dialog.title("Customize PowerPoint Remote Layout")
        dialog.configure(bg=CARD)
        dialog.transient(self.ppt_remote)
        dialog.resizable(False, False)
        current = self.settings.get("ppt_remote_layout")
        selected = tk.StringVar(value=current if current in ("presenter", "current_next", "all_slides", "vertical", "top_grid") else "presenter")
        tk.Label(dialog, text="CUSTOMIZE LAYOUT", bg=CARD, fg=FG,
                 font=(UI_FONT, 12, "bold")).pack(anchor="w", padx=16, pady=(14, 8))
        options = [
            ("presenter", "Presenter View — Current slide left, Next slide and All Slides right"),
            ("current_next", "Current + Next — Two large side-by-side previews"),
            ("all_slides", "Slide Overview — All Slides gallery fills the workspace"),
            ("vertical", "Vertical Presenter — Current slide above Next and All Slides"),
            ("top_grid", "Main + Slide Cards — Main slide on top, responsive card grid below (5 per row by default)"),
        ]
        for value, label in options:
            tk.Radiobutton(dialog, text=label, variable=selected, value=value,
                           bg=CARD, fg=FG, selectcolor=INPUT, activebackground=CARD,
                           activeforeground=FG, wraplength=440, justify="left",
                           font=(UI_FONT, 9)).pack(anchor="w", padx=16, pady=5)
        tk.Label(dialog, text="You can still resize the panels by dragging their dividers.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 9)).pack(anchor="w", padx=16, pady=(6, 10))
        row = tk.Frame(dialog, bg=CARD)
        row.pack(fill="x", padx=12, pady=(0, 12))
        def apply():
            self.apply_ppt_remote_layout(selected.get(), save=True)
            dialog.destroy()
        self.btn(row, "Cancel", dialog.destroy).pack(side="right", padx=4)
        self.btn(row, "Apply layout", apply, primary=True).pack(side="right", padx=4)
        dialog.update_idletasks()
        x = self.ppt_remote.winfo_rootx() + max(10, (self.ppt_remote.winfo_width() - dialog.winfo_width()) // 2)
        y = self.ppt_remote.winfo_rooty() + max(10, (self.ppt_remote.winfo_height() - dialog.winfo_height()) // 2)
        dialog.geometry(f"+{x}+{y}")
        dialog.grab_set()

    def apply_ppt_remote_layout(self, layout, save=True):
        """Rearrange the existing preview widgets without recreating slide images."""
        if not self.remote_alive() and not hasattr(self, "ppt_body"):
            return
        layout = layout if layout in ("presenter", "current_next", "all_slides", "vertical", "top_grid") else "presenter"
        body, panes = self.ppt_body, self.ppt_panes
        try:
            for widget in (self.ppt_left, self.ppt_right):
                try:
                    body.remove(widget)
                except tk.TclError:
                    pass
            for widget in (self.ppt_next_frame, self.ppt_gal_frame):
                try:
                    panes.remove(widget)
                except tk.TclError:
                    pass
            if getattr(self, "ppt_narrow", False):   # phone width: stack everything
                body.configure(orient="vertical")
                panes.configure(orient="vertical")
                panes.add(self.ppt_next_frame, minsize=80, height=120, stretch="never")
                panes.add(self.ppt_gal_frame, minsize=100, stretch="always")
                body.add(self.ppt_left, minsize=120, height=200, stretch="always")
                body.add(self.ppt_right, minsize=200, stretch="always")
            elif layout == "presenter":
                body.configure(orient="horizontal")
                panes.configure(orient="vertical")
                panes.add(self.ppt_next_frame, minsize=100, height=190, stretch="never")
                panes.add(self.ppt_gal_frame, minsize=140, stretch="always")
                body.add(self.ppt_left, minsize=240, stretch="always")
                body.add(self.ppt_right, minsize=200, width=340, stretch="never")
            elif layout == "current_next":
                body.configure(orient="horizontal")
                panes.configure(orient="horizontal")
                panes.add(self.ppt_next_frame, minsize=180, stretch="always")
                body.add(self.ppt_left, minsize=240, stretch="always")
                body.add(self.ppt_right, minsize=240, stretch="always")
            elif layout == "all_slides":
                body.configure(orient="horizontal")
                panes.configure(orient="vertical")
                panes.add(self.ppt_gal_frame, minsize=180, stretch="always")
                body.add(self.ppt_right, minsize=300, stretch="always")
            elif layout == "vertical":  # current on top, next + gallery below
                body.configure(orient="vertical")
                panes.configure(orient="horizontal")
                panes.add(self.ppt_next_frame, minsize=180, stretch="always")
                panes.add(self.ppt_gal_frame, minsize=180, stretch="always")
                body.add(self.ppt_left, minsize=180, stretch="always")
                body.add(self.ppt_right, minsize=180, stretch="always")
            else:  # top_grid: large current slide above a full-width slide-card grid
                body.configure(orient="vertical")
                panes.configure(orient="vertical")
                panes.add(self.ppt_gal_frame, minsize=180, stretch="always")
                body.add(self.ppt_left, minsize=220, height=430, stretch="always")
                body.add(self.ppt_right, minsize=220, stretch="always")
            body.update_idletasks()
            self.schedule_remote_redraw()
            self.schedule_gallery_draw()
            if save:
                self.settings.set("ppt_remote_layout", layout)
                error = self.settings.save()
                if error:
                    self.ppt_flash(f"Layout applied, but preference could not be saved: {error}")
        except (tk.TclError, AttributeError) as exc:
            print("PowerPoint remote layout:", exc)

    def get_slide(self, number):
        """Best image available right now for a slide; never blocks on PowerPoint."""
        if number in self.slide_cache:
            self.slide_cache.move_to_end(number)
            return self.slide_cache[number]
        if number in self.ppt_hi_ready:
            try:
                im = self.load_image(self.exporter_path(number))
                self.slide_cache[number] = im
                while len(self.slide_cache) > 16:
                    self.slide_cache.popitem(last=False)
                return im
            except Exception:
                pass
        thumb = self.ppt_thumbs[number - 1] if 0 < number <= len(self.ppt_thumbs) else None
        return thumb or None

    # ----- thumbnail gallery (one canvas, only visible rows are drawn) -----
    def gallery_metrics(self):
        """Return responsive card-grid dimensions for the slide gallery."""
        w = max(1, self.ppt_gallery.winfo_width())
        gap = 12
        # At the normal remote-window width this targets five cards per row.
        # As the gallery narrows, columns reduce automatically; on wider
        # windows they can expand without forcing a horizontal scrollbar.
        cols = max(1, min(8, (w + gap) // (190 + gap)))
        card_w = max(110, (w - gap * (cols + 1)) // cols)
        image_w = max(90, card_w - 16)
        image_h = max(50, int(image_w * 9 / 16))
        card_h = image_h + 34
        row_h = card_h + gap
        return w, image_w, image_h, row_h, cols

    def schedule_gallery_draw(self):
        if getattr(self, "_gal_job", None) is None:
            self._gal_job = self.root.after_idle(self.draw_gallery)

    def set_gallery_region(self, w, total):
        region = (0, 0, int(w), int(total))
        if region != self._gal_region:
            self._gal_region = region
            self.ppt_gallery.configure(scrollregion=region)

    def draw_gallery(self):
        self._gal_job = None
        if not self.remote_alive():
            return
        self._drawing = True
        try:
            self._draw_gallery()
        finally:
            self._drawing = False

    def _draw_gallery(self):
        c = self.ppt_gallery
        w, image_w, image_h, row_h, cols = self.gallery_metrics()
        count = self.ppt_count
        rows = (count + cols - 1) // cols
        self.set_gallery_region(w, max(row_h * rows + 8, 1))
        if len(self.thumb_photos) > 250:
            self.thumb_photos.clear()
        top = c.canvasy(0)
        bottom = top + c.winfo_height()
        first_row = max(0, int(top // row_h))
        last_row = min(rows - 1, int(bottom // row_h) + 1)
        c.delete("all")
        cur = self.ppt_last_idx
        gap = 12
        card_w = max(110, (w - gap * (cols + 1)) // cols)
        for row in range(first_row, last_row + 1):
            for col in range(cols):
                n = row * cols + col + 1
                if n > count:
                    break
                x = gap + col * (card_w + gap)
                y = row * row_h + 5
                is_cur = n == cur
                x2, y2 = x + card_w, y + image_h + 30
                c.create_rectangle(x, y, x2, y2,
                                   fill=ROW_CUR if is_cur else ROW,
                                   outline=ACCENT if is_cur else THUMB_LINE,
                                   width=2 if is_cur else 1)
                im = self.ppt_thumbs[n - 1] if n - 1 < len(self.ppt_thumbs) else None
                if im:
                    key = (n, image_w, image_h)
                    photo = self.thumb_photos.get(key)
                    if photo is None:
                        photo = ImageTk.PhotoImage(im.resize((image_w, image_h), RESAMPLE))
                        self.thumb_photos[key] = photo
                    c.create_image(x + (card_w - image_w) // 2, y + 6,
                                   anchor="nw", image=photo)
                else:
                    c.create_rectangle(x + 8, y + 6, x + 8 + image_w, y + 6 + image_h,
                                       fill="#000000", outline=THUMB_LINE)
                    c.create_text(x + card_w // 2, y + 6 + image_h // 2,
                                  text="…" if im is None else "no preview", fill=MUTED)
                c.create_text(x + card_w // 2, y + image_h + 20,
                              text=f"Slide {n}", anchor="center", fill=FG,
                              font=(UI_FONT, 9, "bold"))

    def gallery_scroll_set(self, first, last):
        self.ppt_gal_bar.set(first, last)
        if not self._drawing:
            self.schedule_gallery_draw()

    def gallery_yview(self, *args):
        self.ppt_gallery.yview(*args)
        self.schedule_gallery_draw()

    def gallery_scroll(self, steps):
        if self.remote_alive():
            self.ppt_gallery.yview_scroll(int(steps), "units")

    def gallery_see(self, n):
        c = self.ppt_gallery
        _, _, _, rh, cols = self.gallery_metrics()
        rows = (self.ppt_count + cols - 1) // cols
        total = rh * rows
        if total <= 0:
            return
        self.set_gallery_region(max(1, c.winfo_width()), total)
        row = (n - 1) // cols
        row_top, row_bottom = row * rh, (row + 1) * rh
        view_top = c.canvasy(0)
        view_bottom = view_top + c.winfo_height()
        if row_top < view_top or row_bottom > view_bottom:
            c.yview_moveto(max(0.0, (row_top - max(0, (c.winfo_height() - rh) // 2)) / total))

    def gallery_click(self, e):
        w, _, _, rh, cols = self.gallery_metrics()
        gap = 12
        card_w = max(110, (w - gap * (cols + 1)) // cols)
        x = self.ppt_gallery.canvasx(e.x)
        y = self.ppt_gallery.canvasy(e.y)
        col = int(max(0, x - gap) // (card_w + gap))
        row = int(max(0, y - 5) // rh)
        # Ignore clicks in the gutters between cards.
        card_left = gap + col * (card_w + gap)
        if col >= cols or x < card_left or x > card_left + card_w:
            return
        n = row * cols + col + 1
        if 1 <= n <= self.ppt_count:
            self.ppt_goto(n)

    # ----- slide show control -----
    def ppt_goto(self, number):
        self.ppt_cmd("goto", max(1, min(max(1, self.ppt_count), int(number))))

    def ppt_next(self):
        self.ppt_cmd("next")

    def ppt_previous(self):
        self.ppt_cmd("prev")

    def ppt_end(self):
        self.stop_ppt()

    def apply_ppt_state(self, idx, ended, force=False):
        if not self.remote_alive():
            return
        if ended:
            self.ppt_ended = True
            self.ppt_position.config(text="Show ended")
            self.ppt_next_btn.config(state="disabled")
            return
        self.ppt_ended = False
        if idx == self.ppt_last_idx and not force:
            return
        self.ppt_last_idx = idx
        count = self.ppt_count
        self.ppt_position.config(text=f"Slide {idx} of {count}")
        at_end = idx >= count and not self.settings.get("ppt_loop")
        self.ppt_next_btn.config(state="normal", text="Last slide" if at_end else "Next ▶")
        self.update_sources()
        self.gallery_see(idx)
        self.schedule_gallery_draw()

    def ppt_flash(self, text):
        if self.remote_alive():
            self.ppt_note.config(text=text, fg=ACCENT_TXT)
            self.root.after(3500, lambda: self.remote_alive() and self.ppt_note.config(text=""))
