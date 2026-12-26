"""Lyrics and saved songs: methods of App, moved out of display_control.py.

Names such as tk or BG come from display_control (see app_parts.py)."""

import safe_store
import recently_deleted


class LyricsPages:
    # ---------- saved lyrics library ----------
    def load_lyrics(self):
        try:
            source = LYRICS_FILE
            legacy = APP_DIR / "saved_lyrics.json"
            if not source.exists() and legacy.exists():
                source = legacy
            data = safe_store.read_json(source)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def save_lyrics(self):
        try:
            LYRICS_FILE.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(self.lyrics_songs, ensure_ascii=False, indent=2)
            safe_store.write_text(LYRICS_FILE, payload)
            return True
        except Exception as e:
            messagebox.showerror("Saved Lyrics", f"Could not save lyrics.\n\n{e}", parent=self.root)
            return False

    # ---------- recently deleted ----------
    def trash_file(self):
        return LYRICS_FILE.parent / "deleted_songs.json"

    def trash_song(self, song, by):
        try:
            recently_deleted.add(self.trash_file(), song, by)
            return True
        except OSError:
            return False

    def deleted_songs(self):
        return [recently_deleted.describe(e) for e in recently_deleted.load(self.trash_file())]

    def restore_song(self, entry_id):
        """Put a deleted song back. Returns False when it is no longer in the list or cannot be saved."""
        entry = next((e for e in recently_deleted.load(self.trash_file()) if e.get("id") == entry_id), None)
        if entry is None:
            return False
        song = dict(entry["song"])
        if song.get("folder") not in self.lyrics_folders:
            song.pop("folder", None)
        self.lyrics_songs.append(song)
        if not self.save_lyrics():
            self.lyrics_songs.pop()
            return False
        try:
            recently_deleted.remove(self.trash_file(), entry_id)
        except OSError:
            pass                      # it is back; at worst it stays listed
        return True

    def show_recently_deleted(self):
        d = tk.Toplevel(self.lyrics_manager)
        d.title("Recently deleted")
        d.configure(bg=CARD, padx=12, pady=12)
        d.transient(self.lyrics_manager)
        box = tk.Listbox(d, width=60, height=12, bg=INPUT, fg=FG, highlightthickness=0)
        box.pack(fill="both", expand=True)
        shown = []

        def draw():
            shown[:] = self.deleted_songs()
            box.delete(0, "end")
            for e in shown:
                box.insert("end", f"{e['title']}   —   {e['by']}, {e['when']}")

        def restore():
            chosen = box.curselection()
            if chosen and self.restore_song(shown[chosen[0]]["id"]):
                self.refresh_lyrics_list()
            draw()

        self.btn(d, "Restore", restore, small=True).pack(pady=(8, 0))
        draw()

    # ---------- import / export ----------
    def export_lyrics_menu(self):
        menu = tk.Menu(self.lyrics_manager, tearoff=0)
        song = self.selected_song()
        if song:
            menu.add_command(label=f"Selected song: {song.get('title', 'Song')}",
                             command=lambda: self.export_lyrics([song], [], song.get("title", "Song")))
        for name in self.lyrics_folders:
            inside = [x for x in self.lyrics_songs if x.get("folder") == name]
            menu.add_command(label=f"Folder: {name} ({len(inside)})",
                             command=lambda n=name, i=inside: self.export_lyrics(i, [n], n))
        menu.add_separator()
        menu.add_command(label="Everything", command=lambda: self.export_lyrics(
            self.lyrics_songs, self.lyrics_folders, "All lyrics"))
        menu.tk_popup(*self.lyrics_manager.winfo_pointerxy())

    def export_lyrics(self, songs, folders, name):
        folders = list(folders) + [x["folder"] for x in songs if x.get("folder") and x["folder"] not in folders]
        folders = list(dict.fromkeys(folders))
        if not songs and not folders:
            messagebox.showinfo("Export", "There are no songs to export.", parent=self.lyrics_manager)
            return
        path = filedialog.asksaveasfilename(
            parent=self.lyrics_manager, title="Export lyrics", defaultextension=lyrics_transfer.EXTENSION,
            initialfile=re.sub(r'[<>:"/\\|?*]', "-", name).strip() or "Lyrics",
            filetypes=[("Lyrics export", "*" + lyrics_transfer.EXTENSION)])
        if not path:
            return
        try:
            self.lyrics_manager.configure(cursor="watch")
            self.lyrics_manager.update_idletasks()
            missing = lyrics_transfer.export_file(path, songs, folders, self.lyrics_style, SONG_BG_KEYS)
        except Exception as e:
            messagebox.showerror("Export", f"Could not export.\n\n{e}", parent=self.lyrics_manager)
            return
        finally:
            self.lyrics_manager.configure(cursor="")
        note = f"Exported {len(songs)} song(s).\n\n{path}"
        if missing:
            note += "\n\nThese background files were not found, so they are NOT included:\n" + "\n".join(missing[:8])
        messagebox.showinfo("Export", note, parent=self.lyrics_manager)

    def import_lyrics(self):
        path = filedialog.askopenfilename(
            parent=self.lyrics_manager, title="Import lyrics",
            filetypes=[("Lyrics export", "*" + lyrics_transfer.EXTENSION), ("All files", "*.*")])
        if not path:
            return
        try:
            self.lyrics_manager.configure(cursor="watch")
            self.lyrics_manager.update_idletasks()
            incoming = lyrics_transfer.read_file(path, DATA_DIR / "lyrics_media")
        except Exception as e:
            messagebox.showerror("Import", f"Could not import this file.\n\n{e}", parent=self.lyrics_manager)
            return
        finally:
            self.lyrics_manager.configure(cursor="")
        # Text style and transitions are shared by all songs, so ask before replacing them.
        use_style = not self.lyrics_songs or messagebox.askyesno(
            "Import", "Also use the text style, transitions and default background from this file?\n\n"
            "Yes: looks the same as on the other PC (this also affects songs already here).\n"
            "No: keep this PC's settings. Imported songs still keep their own backgrounds.",
            parent=self.lyrics_manager)
        old_songs, old_folders = self.lyrics_songs, self.lyrics_folders
        songs, folders, added, updated = lyrics_transfer.merge(old_songs, old_folders, incoming)
        self.lyrics_songs, self.lyrics_folders = songs, folders
        if not (self.save_lyrics() and self.save_folders()):
            self.lyrics_songs, self.lyrics_folders = old_songs, old_folders
            return
        if use_style:
            for key, value in {**incoming["style"], **incoming["default_bg"]}.items():
                if key in lyrics_transfer.PROFILE_KEYS:
                    self.lyrics_style.setdefault(key, {}).update(value)
                else:
                    self.lyrics_style[key] = value
            try:
                temp = LYRICS_STYLE_FILE.with_suffix(".json.tmp")
                temp.write_text(json.dumps(self.lyrics_style, indent=2), encoding="utf-8")
                temp.replace(LYRICS_STYLE_FILE)
            except Exception as e:
                messagebox.showerror("Import", f"Songs imported, but the style was not saved.\n\n{e}",
                                     parent=self.lyrics_manager)
        self.lyrics_open_folders.update(incoming["folders"])
        self.refresh_lyrics_list()
        self.refresh_lyrics_display()
        self.draw_lyrics_manager_preview()
        messagebox.showinfo("Import", f"Added {added} song(s), updated {updated}.", parent=self.lyrics_manager)

    def selected_song(self):
        i = getattr(self, "lyrics_selected_index", None)
        return self.lyrics_songs[i] if i is not None and 0 <= i < len(self.lyrics_songs) else None

    def open_lyrics_library(self, mon):
        self.lyrics_target = mon
        if self.lyrics_manager is not None:
            try:
                if self.lyrics_manager.winfo_exists():
                    self.lyrics_manager.deiconify(); self.lyrics_manager.lift(); self.refresh_lyrics_list()
                    self.fill_stage_picker(); return
            except tk.TclError: pass
        win = self.lyrics_manager = tk.Toplevel(self.root)
        win.title(f"Saved Lyrics – {self.display_name(mon)}")
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = min(1100, max(640, sw - 60)), min(760, max(440, sh - 90))
        win.geometry(f"{ww}x{wh}+{max(0,(sw-ww)//2)}+{max(0,(sh-wh)//2)}")
        win.minsize(min(360, ww), min(520, wh)); win.configure(bg=BG)
        self.maximize(win)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        head = tk.Frame(win, bg=CARD); head.pack(fill="x", padx=12, pady=12)
        flow(head, [tk.Label(head, text="SAVED LYRICS", bg=CARD, fg=FG, font=(UI_FONT, 16, "bold")),
                    tk.Label(head, text=f"Presenting to {self.display_name(mon)}", bg=CARD, fg=MUTED),
                    self.btn(head, "⚡  Performance", self.open_performance, small=True),
                    self.btn(head, "▦  Customize Layout", self.customize_lyrics_layout, small=True)],
             right=2, pady=8)
        body = tk.Frame(win, bg=BG); body.pack(fill="both", expand=True, padx=12, pady=(0,12))
        # The bar between the two panels can be dragged to resize them.
        panes = tk.PanedWindow(body, orient="horizontal", bg=BG, bd=0, sashwidth=8,
                               sashrelief="flat", sashcursor="sb_h_double_arrow", opaqueresize=True)
        panes.pack(fill="both", expand=True)
        left = tk.Frame(panes, bg=CARD)
        left.pack_propagate(False)
        panes.add(left, width=max(220, min(360, int(ww * .36))), minsize=220, stretch="never")
        tk.Label(left, text="Find a song", bg=CARD, fg=FG, font=(UI_FONT, 10, "bold")).pack(anchor="w", padx=10,pady=(10,4))
        self.lyrics_search_var = tk.StringVar()
        ent=tk.Entry(left,textvariable=self.lyrics_search_var,bg=INPUT,fg=FG,insertbackground=FG,relief="flat",font=(UI_FONT,11),width=28)
        ent.pack(fill="x", padx=10,pady=(0,8)); ent.bind("<KeyRelease>",lambda e:self.refresh_lyrics_list())
        # Scrollable saved-song accordion. Each expanded song reveals its lyric
        # sections as individual cards, while preserving the existing JSON format.
        self.lyrics_selected_index = None
        # Start with every saved song collapsed. Users can expand a song
        # manually when they want to browse its lyric sections.
        self.lyrics_expanded_index = None
        self._lyrics_accordion_initialized = True
        self.btn(left, "＋ New Folder", self.new_folder, small=True).pack(fill="x", padx=10, pady=(0, 4))
        transfer = tk.Frame(left, bg=CARD)
        transfer.pack(fill="x", padx=8, pady=(0, 4))
        for label, fn in (("Import…", self.import_lyrics), ("Export…", self.export_lyrics_menu)):
            self.btn(transfer, label, fn, small=True).pack(side="left", padx=2, expand=True, fill="x")
        list_shell = tk.Frame(left, bg=INPUT)
        list_shell.pack(fill="both", expand=True, padx=10, pady=4)
        self.lyrics_list_canvas = tk.Canvas(list_shell, bg=INPUT, highlightthickness=0, bd=0)
        list_scroll = ttk.Scrollbar(list_shell, orient="vertical", command=self.lyrics_list_canvas.yview)
        self.lyrics_list_canvas.configure(yscrollcommand=list_scroll.set)
        list_scroll.pack(side="right", fill="y")
        self.lyrics_list_canvas.pack(side="left", fill="both", expand=True)
        self.lyrics_list_frame = tk.Frame(self.lyrics_list_canvas, bg=INPUT)
        self._lyrics_list_window = self.lyrics_list_canvas.create_window(
            (0, 0), window=self.lyrics_list_frame, anchor="nw")
        def fit_lyrics_list_region(_e=None):
            """Scroll region is never smaller than the visible area, so a short list stays at the
            top instead of sliding into the middle when the mouse wheel is used."""
            try:
                c = self.lyrics_list_canvas
                view_h = max(1, c.winfo_height())
                content_h = self.lyrics_list_frame.winfo_reqheight()
                c.configure(scrollregion=(0, 0, max(1, c.winfo_width()), max(content_h, view_h)))
                if content_h <= view_h:
                    c.yview_moveto(0)
            except tk.TclError:
                pass

        def lyrics_list_wheel(steps):
            try:
                c = self.lyrics_list_canvas
                if self.lyrics_list_frame.winfo_reqheight() > c.winfo_height():
                    c.yview_scroll(steps, "units")
                    repaint_later(c)
            except tk.TclError:
                pass

        self.lyrics_list_frame.bind("<Configure>", fit_lyrics_list_region)
        smooth_scrollbar(self.lyrics_list_canvas, list_scroll)
        list_size = {"width": 0, "job": None}
        def rewrap_list():                # song names and lyrics wrap to the new panel width
            list_size["job"] = None
            if self.lyrics_list_canvas.winfo_exists():
                wrap = max(180, self.lyrics_list_canvas.winfo_width() - 65)
                for label in self._lyric_cards:
                    if label.winfo_exists():
                        label.configure(wraplength=wrap)
                win.after_idle(fit_lyrics_list_region)
        def on_list_resize(e):
            self.lyrics_list_canvas.itemconfigure(self._lyrics_list_window, width=e.width)
            fit_lyrics_list_region()
            if e.width != list_size["width"]:
                list_size["width"] = e.width
                if list_size["job"]:
                    win.after_cancel(list_size["job"])
                list_size["job"] = win.after(150, rewrap_list)
        self.lyrics_list_canvas.bind("<Configure>", on_list_resize)
        self.wheel_targets[str(win)] = lyrics_list_wheel
        actions=tk.Frame(left,bg=CARD)
        actions.pack(fill="x",padx=8,pady=8,side="bottom",before=list_shell)   # keep visible when short
        for label,fn in (("＋ New",self.new_lyric),("Edit",self.edit_lyric),("Delete",self.delete_lyric)):
            self.btn(actions,label,fn,small=True).pack(side="left",padx=2,expand=True,fill="x")
        self.btn(left,"Recently deleted",self.show_recently_deleted,small=True).pack(fill="x",padx=10,side="bottom",before=list_shell)
        right=tk.Frame(panes,bg=CARD)
        panes.add(right, minsize=360, stretch="always")
        tk.Label(right,text="PRESENTATION PREVIEW",bg=CARD,fg=MUTED,font=(UI_FONT,10,"bold")).pack(anchor="w",padx=12,pady=(12,5))
        self.lyrics_preview=tk.Canvas(right,bg=self.lyrics_style.get("background","#081326"),highlightthickness=0,relief="flat",width=1,height=80)
        self.lyrics_preview.pack(fill="both",expand=True,padx=12,pady=5)
        self.lyrics_preview.bind("<Configure>", self.lyrics_preview_resized)
        self._preview_size = None
        self._preview_settle_job = None
        self._preview_still = None
        self._lyrics_preview_phase = 0.0
        self._lyrics_preview_job = None
        stage_row = tk.Frame(right, bg=CARD)
        stage_row.pack(fill="x", padx=12, pady=(0, 8), side="bottom", before=self.lyrics_preview)
        self.stage_pick = ttk.Combobox(stage_row, state="readonly", width=26, postcommand=self.fill_stage_picker)
        self.stage_pick.bind("<<ComboboxSelected>>", lambda e: self.choose_stage_monitor())
        self.stage_start = self.btn(stage_row, "Start", self.start_stage, small=True, primary=True)
        self.stage_stop = self.btn(stage_row, "Stop", lambda: self.stop_stage("lyrics"), small=True)
        flow(stage_row, [tk.Label(stage_row, text="Stage screen", bg=CARD, fg=FG), self.stage_pick,
                         self.stage_start, self.stage_stop])
        self.fill_stage_picker()
        self.sync_stage_buttons()
        ctr=tk.Frame(right,bg=CARD); ctr.pack(fill="x",padx=12,pady=8)
        controls = [
            self.btn(ctr,"◀ Previous",lambda:self.lyrics_step(-1),small=True),
            self.btn(ctr,"Next ▶",lambda:self.lyrics_step(1),small=True,primary=True),
            self.btn(ctr,"Present song",self.present_selected_lyrics,small=True,primary=True),
            self.btn(ctr,"Background & Effects",self.lyrics_background_settings,small=True)]

        def arrange_controls(e):
            columns = 4 if e.width >= 560 else 2
            if columns == getattr(ctr, "_columns", None):
                return
            ctr._columns = columns
            for c in range(4):
                ctr.grid_columnconfigure(c, weight=1 if c < columns else 0,
                                         uniform="lyric-actions" if c < columns else "")
            for i, button in enumerate(controls):
                button.grid(row=i // columns, column=i % columns, sticky="ew", padx=3, pady=2)
        ctr.bind("<Configure>", arrange_controls)
        ctr.pack_configure(side="bottom", before=self.lyrics_preview)     # never pushed off screen

        slides = tk.Frame(panes, bg=CARD)
        self.lyrics_slides_title = tk.Label(slides, bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold"))
        self.lyrics_slides_title.pack(anchor="w", padx=10, pady=(12, 5))
        bar = ttk.Scrollbar(slides, orient="vertical")
        bar.pack(side="right", fill="y", pady=(0, 10))
        self.lyrics_slides = tk.Text(slides, bg=INPUT, fg=FG, relief="flat", wrap="word", width=1, height=1,
                                     font=(UI_FONT, 11), padx=8, pady=8, cursor="hand2", state="disabled",
                                     yscrollcommand=bar.set)
        self.lyrics_slides.pack(fill="both", expand=True, padx=(10, 0), pady=(0, 10))
        bar.config(command=self.lyrics_slides.yview)
        self.lyrics_parts = dict(panes=panes, songs=left, preview=right, slides=slides,
                                 stage=stage_row, controls=ctr, narrow=False)
        self._lyrics_slides_key = None

        def arrange_panes(e):
            if (e.width < 700) != self.lyrics_parts["narrow"]:
                self.lyrics_parts["narrow"] = e.width < 700
                self.apply_lyrics_layout()
        panes.bind("<Configure>", arrange_panes)
        self.apply_lyrics_layout()
        self.watch_lyric_slides()
        self.refresh_lyrics_list()
        self.animate_lyrics_manager_preview()

    def lyrics_preview_resized(self, event):
        """While the size keeps changing, only slide the finished picture to the middle. The preview
        is prepared again once, shortly after the dragging stops."""
        cv = self.lyrics_preview
        size = (event.width, event.height)
        old, self._preview_size = self._preview_size, size
        if old == size:
            return
        if old is None:
            self.draw_lyrics_manager_preview()
            return
        cv.move("all", (size[0] - old[0]) / 2, (size[1] - old[1]) / 2)
        if self._preview_settle_job:
            cv.after_cancel(self._preview_settle_job)
        self._preview_settle_job = cv.after(160, self.lyrics_preview_settled)

    def lyrics_preview_settled(self):
        self._preview_settle_job = None
        self._preview_still = None
        if self.lyrics_preview.winfo_exists():
            self.lyrics_preview.delete("all")      # the moved picture goes back to the corner
            self.draw_lyrics_manager_preview()

    def draw_lyrics_manager_preview(self):
        cv=getattr(self,"lyrics_preview",None)
        if cv is None or not cv.winfo_exists(): return
        if getattr(self, "_preview_settle_job", None): return      # still being resized
        w,h=max(1,cv.winfo_width()),max(1,cv.winfo_height())
        style=self.style_for(self.selected_song()); bg=style.get("background","#081326"); effect=style.get("effect","Aurora")
        image_path=style.get("image","")
        live = next((getattr(d, "_moving_bg", None) for d in self.windows.values() if d.mode == "lyrics"
                     and all(d.arg.get("style", {}).get(k) == style.get(k) for k in SONG_BG_KEYS)), None)
        # Over a video, words that are standing still are left alone: only the picture is repainted.
        song = self.selected_song()
        still = (w, h, bg, self.lyrics_page, song and song.get("lyrics"), live is not None,
                 repr([style.get(k) for k in SONG_BG_KEYS + ("text_color", "font")]))
        if still == getattr(self, "_preview_still", None):
            if draw_moving_background(self, cv, style, w, h, bg, "_lyrics_preview_media_photo",
                                      shade=True, borrow=live):
                return
        self._preview_still = None
        cv.delete("!movingbg")      # keep the video picture, redraw everything on top of it
        media_drawn=draw_moving_background(self,cv,style,w,h,bg,"_lyrics_preview_media_photo",
                                           shade=True, borrow=live)
        if media_drawn: effect="None"
        if not media_drawn:
            cv.delete("movingbg")
        if media_drawn:
            pass
        elif image_path and os.path.isfile(image_path):
            try:
                im=Image.open(image_path).convert("RGB"); scale=max(w/im.width,h/im.height)
                im=im.resize((int(im.width*scale),int(im.height*scale)),RESAMPLE)
                x=max(0,(im.width-w)//2); y=max(0,(im.height-h)//2); im=im.crop((x,y,x+w,y+h))
                im=ImageEnhance.Brightness(im).enhance(max(0.0,float(style.get("brightness",100))/100.0))
                im=ImageEnhance.Contrast(im).enhance(max(0.0,float(style.get("contrast",100))/100.0))
                im=ImageEnhance.Color(im).enhance(max(0.0,float(style.get("saturation",100))/100.0))
                blur_amount=max(0.0,float(style.get("softness",0))/25.0)
                if blur_amount: im=im.filter(ImageFilter.GaussianBlur(radius=blur_amount))
                opacity=max(0.0,min(1.0,float(style.get("effect_opacity",100))/100.0))
                if opacity<1.0: im=Image.blend(Image.new("RGB",im.size,bg),im,opacity)
                self._lyrics_preview_photo=ImageTk.PhotoImage(im); cv.create_image(0,0,image=self._lyrics_preview_photo,anchor="nw")
            except Exception: cv.configure(bg=bg)
        else: cv.configure(bg=LyricsEffectCanvas(cv,style,bg)._adjust(bg))
        fx=LyricsEffectCanvas(cv,style,bg)
        phase=getattr(self,"_lyrics_preview_phase",0.0)
        mode=style.get("mode", "Praise")
        if effect in ("Aurora","Moving waves"):
            palette=(("#35104f","#741b55","#bd3e38","#5a1b72","#1c3b78") if mode == "Praise" else ("#102b4c","#183d62","#244c70","#172c50","#30466a"))
            for j,color in enumerate(palette):
                y=h*(.2+j*.15)+math.sin(phase+j)*h*.055
                fx.create_oval(-w*.2,y-h*.18,w*1.2,y+h*.2,fill=color,outline="",stipple="gray50")
        elif effect=="Light beams":
            beam_color="#ffb347" if mode == "Praise" else "#9bc8f5"
            for j in range(7):
                x=j*w/6+math.sin(phase+j)*w*.08
                fx.create_polygon(x-12,0,x+12,0,x+w*.10,h,x-w*.10,h,fill=beam_color,outline="",stipple="gray75")
        elif effect=="Floating particles":
            import random
            if not getattr(self,"_lyrics_preview_particles",None):
                self._lyrics_preview_particles=[(random.random(),random.random(),random.uniform(.5,2.0)) for _ in range(45)]
            for x,y,r in self._lyrics_preview_particles:
                yy=(y-phase*.012*r)%1; fx.create_oval(x*w-2,yy*h-2,x*w+2,yy*h+2,fill="#c5e5ff",outline="")
        elif effect=="Starfield":
            import random
            if not getattr(self,"_lyrics_preview_particles",None):
                self._lyrics_preview_particles=[(random.random(),random.random(),random.uniform(.5,3)) for _ in range(65)]
            for x,y,r in self._lyrics_preview_particles:
                rr=1+int((math.sin(phase*2+r)+1)*1.2); fx.create_oval(x*w-rr,y*h-rr,x*w+rr,y*h+rr,fill="#f1f6ff",outline="")
        elif effect in ("Heavenly clouds", "Soft waves", "Purple and blue waves"):
            cloud_colors = ("#d6e8ff", "#9dbbe8", "#718fc4") if effect == "Heavenly clouds" else (
                ("#153b68", "#245a83", "#397aa0") if effect == "Soft waves" else ("#32105f", "#174b91", "#54218b"))
            for j,color in enumerate(cloud_colors):
                x=math.sin(phase*(.45+j*.12)+j*1.7)*w*.18; y=h*(.24+j*.25)+math.cos(phase+j)*h*.035
                fx.create_oval(-w*.25+x,y-h*.17,w*.72+x,y+h*.17,fill=color,outline="",stipple="gray50")
                fx.create_oval(w*.35-x,y-h*.12,w*1.25-x,y+h*.18,fill=color,outline="",stipple="gray50")
        elif effect in ("Golden particles", "Floating bokeh", "Falling snow", "Fire embers"):
            import random
            if not getattr(self,"_lyrics_preview_particles",None):
                self._lyrics_preview_particles=[(random.random(),random.random(),random.uniform(.6,2.4)) for _ in range(65)]
            color={"Golden particles":"#ffd66b","Floating bokeh":"#b9d9ff","Falling snow":"#ffffff","Fire embers":"#ff7838"}[effect]
            for x,y,speed in self._lyrics_preview_particles:
                yy=((y+phase*speed*.012) if effect=="Falling snow" else (y-phase*speed*.009))%1
                r=1.5+speed*(2.0 if effect=="Floating bokeh" else 1.0)
                fx.create_oval(x*w-r,yy*h-r,x*w+r,yy*h+r,fill=color,outline="",stipple="gray50" if effect=="Floating bokeh" else "")
        elif effect in ("Worship lights", "Light rays"):
            colors=("#ffd166","#fff0b3","#e7a83e") if effect=="Worship lights" else ("#b9d9ff","#ffffff","#8ebcff")
            for j in range(5):
                x=w*(.12+j*.19)+math.sin(phase*.7+j)*w*.09
                fx.create_polygon(x-7,0,x+7,0,x+w*.12,h,x-w*.12,h,fill=colors[j%len(colors)],outline="",stipple="gray75")
        elif effect=="Glowing cross":
            cx,cy=w*.5,h*.48; glow="#f6d98a" if mode=="Praise" else "#c7ddff"
            fx.create_rectangle(cx-10,cy-h*.22,cx+10,cy+h*.23,fill=glow,outline="",stipple="gray75")
            fx.create_rectangle(cx-w*.12,cy-h*.10,cx+w*.12,cy-h*.02,fill=glow,outline="",stipple="gray75")
        elif effect in LYRICS_EXTENDED_THEME_SET:
            self._lyrics_preview_particles = draw_extended_lyrics_theme(
                fx, effect, mode, w, h, phase, getattr(self, "_lyrics_preview_particles", None))
        elif effect in MOTION_THEME_SET:
            draw_motion_theme(self, cv, effect, w, h, phase, style, "_lyrics_preview_motion_photo")
        idx=self.selected_lyric_index() if hasattr(self,"lyrics_selected_index") else None
        song=self.lyrics_songs[idx] if idx is not None else None
        pages=[x.strip() for x in re.split(r"\n\s*\n",song.get("lyrics","").strip()) if x.strip()] if song else []
        page=pages[min(self.lyrics_page,max(0,len(pages)-1))] if pages else ("Select a song or add a new song" if not song else "")
        if not media_drawn:     # over a video the darker box is already part of the picture
            cv.create_rectangle(w*.06,h*.18,w*.94,h*.86,fill="#000000",stipple="gray25",outline="")
        preview_size=max(20,int(min(w,h)*.075))
        now = time.monotonic()
        preview_page = getattr(self, "_lyrics_preview_anim_page", None)
        if preview_page != self.lyrics_page:
            self._lyrics_preview_anim_page = self.lyrics_page
            preview_in = style.get("lyrics_in_effect", "Fade In")
            preview_out = style.get("lyrics_out_effect", "Fade Out")
            if style.get("auto_transition", False):
                preview_in = random.choice(LYRICS_ENTRANCE_EFFECTS)
                preview_out = random.choice(LYRICS_EXIT_EFFECTS)
            self._lyrics_preview_anim = {"started": now, "old": getattr(self, "_lyrics_preview_anim_text", ""),
                                         "new": page, "in_effect": preview_in, "out_effect": preview_out}
            self._lyrics_preview_anim_text = page
        anim = getattr(self, "_lyrics_preview_anim", None)
        in_name = anim.get("in_effect", style.get("lyrics_in_effect", "Fade In")) if anim else style.get("lyrics_in_effect", "Fade In")
        out_name = anim.get("out_effect", style.get("lyrics_out_effect", "Fade Out")) if anim else style.get("lyrics_out_effect", "Fade Out")
        duration = max(80, int(style.get("lyrics_in_duration", 650)))
        out_duration = max(80, int(style.get("lyrics_out_duration", 350)))
        elapsed = (now - anim["started"]) * 1000 if anim else duration
        showing = page
        progress = min(1.0, max(0.0, elapsed / duration))
        effect_name = in_name
        if anim and anim.get("old") and elapsed < out_duration:
            showing = anim["old"]
            progress = min(1.0, max(0.0, elapsed / out_duration))
            effect_name = out_name
        elif anim:
            progress = min(1.0, max(0.0, (elapsed if not anim.get("old") else elapsed-out_duration) / duration))
        x, y, size_now = w/2, h*.53, preview_size
        direction = style.get("lyrics_direction", "Left")
        if effect_name in ("Typewriter", "Wipe In", "Wipe Out"):
            showing = showing[:max(0, int(len(showing)*progress))]
        if effect_name in ("Fly In", "Fly Out", "Slide In", "Slide Out") and direction != "None":
            distance = (1-progress) if "In" in effect_name else progress
            if direction in ("Left", "Right"):
                x += (-1 if direction == "Left" else 1) * w*.7*distance
            else:
                y += (-1 if direction == "Top" else 1) * h*.45*distance
        if effect_name in ("Zoom In", "Zoom Out", "Shrink Out"):
            size_now = max(1, int(preview_size * (progress if "In" in effect_name else 1-progress)))
        if effect_name in ("Rise In", "Float In", "Drop In", "Fall Out") and direction != "None":
            y += h*.25*(1-progress) * (-1 if direction == "Bottom" else 1)
        if effect_name in ("Fade In", "Fade Out", "Dissolve", "Glow In"):
            try:
                target = tuple(int(style.get("text_color", "#ffffff")[i:i+2],16) for i in (1,3,5))
                back = tuple(int(bg[i:i+2],16) for i in (1,3,5))
                factor = progress if "In" in effect_name else 1-progress
                color = "#{:02x}{:02x}{:02x}".format(*[int(back[j]*(1-factor)+target[j]*factor) for j in range(3)])
            except Exception:
                color = style.get("text_color", "#ffffff")
        else:
            color = style.get("text_color", "#ffffff")
        preview_font=(style.get("font","Segoe UI"),max(1,size_now),"bold")
        cv.create_text(x+1,y+1,text=showing,fill="#101522",font=preview_font,width=int(w*.84),justify="center")
        cv.create_text(x,y,text=showing,fill=color,font=preview_font,width=int(w*.84),justify="center")
        if media_drawn and elapsed >= duration + (out_duration if anim and anim.get("old") else 0) \
                and cv.find_withtag("movingbg"):
            self._preview_still = still

    def animate_lyrics_manager_preview(self):
        if not self.lyrics_manager or not self.lyrics_manager.winfo_exists(): return
        style=self.style_for(self.selected_song())
        speed=max(0.1,min(3.0,float(style.get("motion_speed",100))/100.0))
        began = time.time()
        step = min(0.2, began - getattr(self, "_preview_tick", began - 0.08))
        self._preview_tick = began
        self._lyrics_preview_phase=getattr(self,"_lyrics_preview_phase",0.0)+.06*speed*step/0.08
        resizing = getattr(self, "_preview_settle_job", None)
        self.draw_lyrics_manager_preview()
        anim = getattr(self, "_lyrics_preview_anim", None)
        length = int(style.get("lyrics_in_duration", 650)) + int(style.get("lyrics_out_duration", 350))
        smooth = style.get("bg_media") or (anim and (time.monotonic() - anim["started"]) * 1000 < length)
        # slow down only for displays that Tk itself has to draw; the graphics card ones do not need it
        live = any(d.mode == "lyrics" and not (getattr(d, "gpu", None) and d.gpu.ready)
                   for d in self.windows.values())
        goal = performance.get("manager") if live else 33         # the audience display comes first
        wait = max(10, goal - int((time.time() - began) * 1000)) if smooth and not resizing else 80
        self._lyrics_preview_job=self.lyrics_manager.after(wait,self.animate_lyrics_manager_preview)

    def refresh_lyrics_list(self):
        if not hasattr(self, "lyrics_list_frame") or not self.lyrics_list_frame.winfo_exists():
            return
        q = self.lyrics_search_var.get().strip().casefold()
        self.lyrics_filtered = []
        for i, song in enumerate(self.lyrics_songs):
            if q and q not in " ".join(song.get(k, "") for k in ("title", "lyrics", "folder")).casefold():
                continue
            self.lyrics_filtered.append(i)

        if self.lyrics_selected_index not in self.lyrics_filtered:
            self.lyrics_selected_index = next(
                (i for i in self.lyrics_filtered if q or not self.lyrics_songs[i].get("folder")
                 or self.lyrics_songs[i]["folder"] in self.lyrics_open_folders), None)
        # Songs remain collapsed on initial display. None is also preserved
        # during search/refresh unless the user explicitly expands a song.
        if self.lyrics_expanded_index is not None and self.lyrics_expanded_index not in self.lyrics_filtered:
            self.lyrics_expanded_index = None

        for child in self.lyrics_list_frame.winfo_children():
            child.destroy()
        self._lyric_cards = []

        if not self.lyrics_filtered and (q or not self.lyrics_folders):
            tk.Label(self.lyrics_list_frame, text="No saved songs found", bg=INPUT,
                     fg=MUTED, font=(UI_FONT, 10), pady=18).pack(fill="x")
        # folders first, then songs that are in no folder; a search opens every folder with a match
        rows = []
        for name in self.lyrics_folders:
            inside = [i for i in self.lyrics_filtered if self.lyrics_songs[i].get("folder") == name]
            if q and not inside:
                continue
            is_open = bool(q) or name in self.lyrics_open_folders
            rows.append((name, len(inside), is_open))
            if is_open:
                rows.extend(inside)
        loose = [i for i in self.lyrics_filtered if not self.lyrics_songs[i].get("folder")]
        if loose and self.lyrics_folders:
            rows.append(None)
        rows.extend(loose)
        for index in rows:
            if index is None:
                tk.Label(self.lyrics_list_frame, text="Not in a folder", bg=INPUT, fg=MUTED,
                         font=(UI_FONT, 9), anchor="w", padx=7).pack(fill="x", pady=(8, 0))
                continue
            if isinstance(index, tuple):
                self.add_folder_row(*index, bool(q))
                continue
            song = self.lyrics_songs[index]
            indent = (14, 0) if song.get("folder") else 0
            expanded = index == self.lyrics_expanded_index
            selected = index == self.lyrics_selected_index
            bar_bg = ACCENT if selected else BTN
            bar_fg = ON_ACCENT if selected else FG
            bar = tk.Frame(self.lyrics_list_frame, bg=bar_bg, cursor="hand2")
            bar.pack(fill="x", pady=(2, 0), padx=indent)
            title = tk.Label(bar, text=song.get("title", "Untitled song"), bg=bar_bg,
                             fg=bar_fg, font=(UI_FONT, 10, "bold"), anchor="w", padx=7, pady=5)
            title.pack(side="left", fill="x", expand=True)
            arrow = tk.Label(bar, text="▼" if expanded else "▶", bg=bar_bg, fg=bar_fg,
                             font=(UI_FONT, 9, "bold"), padx=8)
            arrow.pack(side="right")
            for widget in (bar, title, arrow):
                widget.bind("<Button-1>", lambda e, idx=index: (self.toggle_lyric_song(idx), "break")[1])
                widget.bind("<Double-Button-1>", lambda e, idx=index: (self.present_lyric_song(idx), "break")[1])

            if expanded:
                section_host = tk.Frame(self.lyrics_list_frame, bg=PANEL, padx=7, pady=6)
                section_host.pack(fill="x", pady=(0, 5), padx=indent)
                sections = [part.strip() for part in re.split(r"\n\s*\n", song.get("lyrics", "").strip()) if part.strip()]
                if not sections:
                    tk.Label(section_host, text="No lyric sections", bg=PANEL, fg=MUTED,
                             font=(UI_FONT, 9), pady=8).pack(fill="x")
                for page_no, section in enumerate(sections):
                    card = tk.Frame(section_host, bg=ROW, highlightthickness=1,
                                    highlightbackground="#a92727", cursor="hand2")
                    card.pack(fill="x", pady=4)
                    card_bg = ROW_CUR if (selected and page_no == self.lyrics_page) else ROW
                    card.configure(bg=card_bg)
                    card_label = tk.Label(card, text=section, bg=card_bg, fg=FG,
                                          font=(UI_FONT, 9), justify="left", anchor="w",
                                          wraplength=max(180, self.lyrics_list_canvas.winfo_width() - 65),
                                          padx=9, pady=9)
                    card_label.pack(fill="x")
                    self._lyric_cards.append(card_label)
                    for widget in (card, card_label):
                        widget.bind("<Button-1>", lambda e, idx=index, page=page_no:
                                    self.select_lyric_section(idx, page))

        self.lyrics_list_canvas.update_idletasks()
        self.lyrics_list_canvas.configure(scrollregion=self.lyrics_list_canvas.bbox("all"))
        self.preview_selected_lyrics()

    def toggle_lyric_song(self, index):
        self.lyrics_selected_index = index
        self.lyrics_expanded_index = None if self.lyrics_expanded_index == index else index
        self.lyrics_page = 0
        self.refresh_lyrics_list()
        self.draw_lyrics_manager_preview()

    def select_lyric_section(self, index, page):
        """Select a lyric card, preview it, and immediately update the target display."""
        self.lyrics_selected_index = index
        self.lyrics_expanded_index = index
        self.lyrics_page = page
        self.refresh_lyrics_list()
        self.lyrics_page = page
        self.draw_lyrics_manager_preview()
        self.send_lyric_section_to_display(index, page)

    def send_lyric_section_to_display(self, index, page):
        if index < 0 or index >= len(self.lyrics_songs):
            return
        song = self.lyrics_songs[index]
        pages = [x.strip() for x in re.split(r"\n\s*\n", song.get("lyrics", "").strip()) if x.strip()]
        if not pages:
            pages = [song.get("lyrics", "").strip()]
        if not pages:
            return
        page = max(0, min(page, len(pages) - 1))
        target = self.lyrics_target
        display = self.windows.get(target.idx) if target is not None else None
        if display is not None and display.mode == "lyrics":
            display.arg.update(title=song.get("title", "Song"), pages=pages,
                               song=song, style=self.style_for(song))
            display.lyrics_page = page
            display.draw_lyrics()
            self.lyrics_page = page
            return
        # If no lyrics window is active on the chosen monitor, launch it there.
        if target is not None:
            here = self.controller_monitor()
            if not here or here.idx != target.idx:
                self.show(target, "lyrics", {"title": song.get("title", "Song"),
                           "pages": pages, "song": song, "style": self.style_for(song)})
                display = self.windows.get(target.idx)
                if display is not None and display.mode == "lyrics":
                    display.lyrics_page = page
                    display.draw_lyrics()
            self.lyrics_page = page

    def present_lyric_song(self, index):
        self.lyrics_selected_index = index
        self.lyrics_expanded_index = index
        self.refresh_lyrics_list()
        self.present_selected_lyrics()

    def selected_lyric_index(self):
        return self.lyrics_selected_index if self.lyrics_selected_index in getattr(self, "lyrics_filtered", []) else None

    def preview_selected_lyrics(self):
        self.lyrics_page = 0
        self.draw_lyrics_manager_preview()

    def edit_lyric_dialog(self, song=None):
        win = tk.Toplevel(self.lyrics_manager)
        win.title("Edit Song" if song else "New Song")
        win.configure(bg=BG)
        win.transient(self.lyrics_manager)
        # Fit within the available screen so the action bar is always visible.
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = min(900, max(620, sw - 100)), min(720, max(480, sh - 100))
        x, y = max(0, (sw - ww) // 2), max(0, (sh - wh) // 2)
        win.geometry(f"{ww}x{wh}+{x}+{y}")
        win.minsize(min(600, ww), min(440, wh))
        win.grid_rowconfigure(3, weight=0)
        win.grid_columnconfigure(0, weight=1)

        tk.Label(win, text="Song title", bg=BG, fg=FG,
                 font=(UI_FONT, 10, "bold")).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))
        picker = tk.Frame(win, bg=BG)
        picker.grid(row=0, column=0, sticky="e", padx=14, pady=(8, 0))
        no_folder = "(No folder)"
        current = song.get("folder", "") if song else self.lyrics_current_folder
        folder_var = tk.StringVar(value=current or no_folder)
        tk.Label(picker, text="Folder", bg=BG, fg=FG, font=(UI_FONT, 10, "bold")).pack(side="left", padx=(0, 6))
        ttk.Combobox(picker, textvariable=folder_var, state="readonly", width=34,
                     values=[no_folder] + self.lyrics_folders).pack(side="left")
        title = tk.Entry(win, bg=INPUT, fg=FG, insertbackground=FG,
                         relief="flat", font=(UI_FONT, 12))
        title.grid(row=1, column=0, sticky="ew", padx=14)
        if song:
            title.insert(0, song.get("title", ""))

        tk.Label(win, text="Lyrics", bg=BG, fg=FG,
                 font=(UI_FONT, 10, "bold")).grid(row=2, column=0, sticky="w", padx=14, pady=(10, 4))

        # Formatting toolbar stays above the editor and remains available while scrolling.
        toolbar = tk.Frame(win, bg=CARD)
        toolbar.grid(row=3, column=0, sticky="new", padx=14, pady=(0, 5))
        editor_row = 4
        win.grid_rowconfigure(editor_row, weight=1)
        text_frame = tk.Frame(win, bg=BG)
        text_frame.grid(row=editor_row, column=0, sticky="nsew", padx=14, pady=(0, 8))
        text_frame.grid_rowconfigure(0, weight=1)
        text_frame.grid_columnconfigure(0, weight=1)

        txt = tk.Text(text_frame, bg=INPUT, fg=FG, insertbackground=FG,
                      relief="flat", font=(UI_FONT, 12), wrap="word", undo=True)
        yscroll = tk.Scrollbar(text_frame, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=yscroll.set)
        txt.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        if song:
            txt.insert("1.0", song.get("lyrics", ""))

        def transform_text(transform):
            try:
                first = txt.index("sel.first")
                last = txt.index("sel.last")
                selected = txt.get(first, last)
                txt.delete(first, last)
                txt.insert(first, transform(selected))
                txt.tag_add("sel", first, f"{first}+{len(transform(selected))}c")
            except tk.TclError:
                content = txt.get("1.0", "end-1c")
                cursor = txt.index("insert")
                txt.delete("1.0", "end")
                txt.insert("1.0", transform(content))
                txt.mark_set("insert", cursor)
            txt.focus_set()

        def uppercase():
            transform_text(str.upper)

        def lowercase():
            transform_text(str.lower)

        def auto_separate():
            raw = txt.get("1.0", "end-1c").replace("\r\n", "\n").replace("\r", "\n")
            section_re = re.compile(
                r"^\s*(?:\[?\s*(?:verse\s*\d*|chorus|pre[- ]?chorus|bridge|"
                r"intro|outro|tag|refrain|interlude)\s*\]?\s*:?)\s*$",
                re.IGNORECASE
            )
            # Preserve verse/chorus labels and existing blank-line breaks.
            # Split long blocks into two-line display sections for readability.
            sections, current = [], []

            def flush_section():
                nonlocal current
                cleaned = [re.sub(r"[ \t]+", " ", line).strip() for line in current if line.strip()]
                if cleaned:
                    sections.append(cleaned)
                current = []

            for raw_line in raw.split("\n"):
                line = raw_line.strip()
                if not line:
                    flush_section()
                else:
                    current.append(line)
            flush_section()

            slides = []
            for section in sections:
                heading = section[0] if section_re.match(section[0]) else ""
                lyrics_lines = section[1:] if heading else section
                if not lyrics_lines:
                    slides.append(heading)
                    continue
                for offset in range(0, len(lyrics_lines), 2):
                    block = lyrics_lines[offset:offset + 2]
                    if heading and offset == 0:
                        block.insert(0, heading)
                    slides.append("\n".join(block))

            if not slides:
                messagebox.showinfo("Auto Separate", "Enter some lyrics first.", parent=win)
                return
            result = "\n\n".join(slides)
            txt.delete("1.0", "end")
            txt.insert("1.0", result)
            txt.tag_remove("sel", "1.0", "end")
            txt.mark_set("insert", "end-1c")
            txt.see("1.0")
            txt.edit_modified(False)
            txt.focus_set()
            messagebox.showinfo(
                "Auto Separate",
                f"Done! Created {len(slides)} lyric slides (2 lines per slide).\\n"
                "You can add or remove blank lines manually to adjust slide breaks.",
                parent=win
            )

        def all_spaces():
            """Turn every non-empty lyric line into its own display slide/section."""
            raw = txt.get("1.0", "end-1c").replace("\r\n", "\n").replace("\r", "\n")
            lines = [line.strip() for line in raw.split("\n") if line.strip()]
            if not lines:
                messagebox.showinfo("All Spaces", "Enter some lyrics first.", parent=win)
                return
            result = "\n\n".join(lines)
            txt.delete("1.0", "end")
            txt.insert("1.0", result)
            txt.tag_remove("sel", "1.0", "end")
            txt.mark_set("insert", "end-1c")
            txt.see("1.0")
            txt.edit_modified(False)
            txt.focus_set()
            messagebox.showinfo(
                "All Spaces",
                f"Done! Separated {len(lines)} lines into individual lyric sections.",
                parent=win
            )

        def clean_formatting():
            raw = txt.get("1.0", "end-1c").replace("\r\n", "\n").replace("\r", "\n")
            # Normalize spaces and collapse 3+ newlines to one blank line.
            raw = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in raw.split("\n"))
            cleaned = re.sub(r"\n{3,}", "\n\n", raw).strip()
            txt.delete("1.0", "end")
            txt.insert("1.0", cleaned)
            txt.tag_remove("sel", "1.0", "end")
            txt.mark_set("insert", "end-1c")
            txt.focus_set()
            slide_count = len([block for block in re.split(r"\n\s*\n", cleaned) if block.strip()])
            messagebox.showinfo(
                "Clean Spacing",
                f"Spacing cleaned. Found {slide_count} slide block(s).\\n"
                "Blank lines are preserved as slide breaks.",
                parent=win
            )

        # Text conversion and verse-spacing controls remain visible above the editor.
        self.btn(toolbar, "Uppercase Converter", uppercase, small=True).pack(side="left", padx=4, pady=5)
        self.btn(toolbar, "Lowercase Converter", lowercase, small=True).pack(side="left", padx=4, pady=5)
        self.btn(toolbar, "Auto Space Verse", auto_separate, small=True, primary=True).pack(side="left", padx=4, pady=5)
        self.btn(toolbar, "All Spaces", all_spaces, small=True).pack(side="left", padx=4, pady=5)

        # A dedicated bottom action bar is outside the expanding editor.
        footer = tk.Frame(win, bg=CARD)
        footer.grid(row=5, column=0, sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        def save():
            name = title.get().strip()
            lyrics = txt.get("1.0", "end-1c").strip()
            if not name or not lyrics:
                messagebox.showwarning("Saved Lyrics", "Enter a song title and lyrics.", parent=win)
                return
            record = {"title": name, "lyrics": lyrics}
            if song is not None and song.get("bg"):
                record["bg"] = song["bg"]
            folder = folder_var.get()
            if folder != no_folder:
                record["folder"] = folder
            previous = list(self.lyrics_songs)
            if song is None or song not in self.lyrics_songs:
                self.lyrics_songs.append(record)
            else:
                idx = self.lyrics_songs.index(song)
                self.lyrics_songs[idx] = record
            if self.save_lyrics():
                if "folder" in record:
                    self.lyrics_open_folders.add(record["folder"])   # show where the song went
                    self.save_folders()
                self.lyrics_selected_index = self.lyrics_songs.index(record)
                self.refresh_lyrics_list()
                win.destroy()
            else:
                self.lyrics_songs = previous

        self.btn(footer, "Cancel", win.destroy).pack(side="right", padx=(4, 14), pady=9)
        self.btn(footer, "Save Song", save, primary=True).pack(side="right", padx=4, pady=9)
        win.bind("<Control-Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        title.focus_set()

    def new_lyric(self): self.edit_lyric_dialog()

    def edit_lyric(self):
        i=self.selected_lyric_index()
        if i is not None: self.edit_lyric_dialog(self.lyrics_songs[i])

    def delete_lyric(self):
        i=self.selected_lyric_index()
        if i is not None and messagebox.askyesno("Delete song",f"Delete '{self.lyrics_songs[i].get('title')}'?",parent=self.lyrics_manager):
            self.trash_song(self.lyrics_songs[i],"Main PC")
            self.lyrics_songs.pop(i); self.save_lyrics(); self.refresh_lyrics_list()

    def lyrics_background_settings(self):
        song = self.selected_song()
        self._default_bg = {k: self.lyrics_style.get(k, "" if k in ("image", "bg_media") else 100)
                            for k in SONG_BG_KEYS}
        self._editing_song = song
        opened_style = json.loads(json.dumps(self.lyrics_style))     # for Cancel
        saved = [False]
        if song:
            self.lyrics_style.update(song.get("bg") or {})
        win = tk.Toplevel(self.lyrics_manager)
        win.title(f"Background for: {song.get('title', 'Song')}" if song else "Default Background & Effects")
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = min(620, max(390, sw - 80)), min(760, max(360, sh - 100))
        win.geometry(f"{ww}x{wh}+{max(0,(sw-ww)//2)}+{max(0,(sh-wh)//2)}")
        win.minsize(min(390, ww), min(360, wh))
        win.configure(bg=BG)
        win.transient(self.lyrics_manager)
        win.grab_set()

        # Keep the action buttons visible while allowing the settings to scroll.
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True)
        canvas = tk.Canvas(body, bg=BG, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = tk.Frame(canvas, bg=BG)
        content_window = canvas.create_window((0, 0), window=content, anchor="nw")

        def update_scroll_region(_event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def fit_content(event):
            canvas.itemconfigure(content_window, width=event.width)

        content.bind("<Configure>", update_scroll_region)
        smooth_scrollbar(canvas, scrollbar)
        canvas.bind("<Configure>", fit_content)

        # Use the app's own per-window wheel handling. The old bind_all/unbind_all here replaced
        # and then removed the main window's mouse-wheel scrolling after the dialog was opened.
        def dialog_wheel(steps):
            if content.winfo_reqheight() > canvas.winfo_height():
                canvas.yview_scroll(steps, "units")

        self.wheel_targets[str(win)] = dialog_wheel

        def forget_dialog_wheel(event):
            if event.widget is win:
                self.wheel_targets.pop(str(win), None)
                if self._default_bg is not None:      # closed: put the shared default back
                    if not saved[0]:                  # drop every change that was only previewed
                        self.lyrics_style.clear()
                        self.lyrics_style.update(opened_style)
                    self.lyrics_style.update(self._default_bg)
                    self._default_bg = self._editing_song = None
                    self.refresh_lyrics_display()
                    self.draw_lyrics_manager_preview()

        win.bind("<Destroy>", forget_dialog_wheel)

        def field(label, var, values=None):
            tk.Label(content, text=label, bg=BG, fg=FG).pack(anchor="w", padx=16, pady=(10, 2))
            if values is not None:
                widget = ttk.Combobox(content, textvariable=var, values=values, state="readonly")
                widget.pack(fill="x", padx=16)
                return widget
            widget = tk.Entry(content, textvariable=var, bg=INPUT, fg=FG,
                              insertbackground=FG, relief="flat")
            widget.pack(fill="x", padx=16)
            return widget

        mode = tk.StringVar(value=self.lyrics_style.get("mode", "Praise"))
        bg = tk.StringVar(value=self.lyrics_style["background"])
        effect = tk.StringVar(value=self.lyrics_style["effect"])
        fg = tk.StringVar(value=self.lyrics_style["text_color"])
        titlec = tk.StringVar(value=self.lyrics_style["title_color"])
        size = tk.StringVar(value=str(self.lyrics_style["font_size"]))
        font = tk.StringVar(value=self.lyrics_style.get("font", "Segoe UI"))
        img = tk.StringVar(value=self.lyrics_style.get("image", ""))

        def current_mode_name():
            return "Praise" if mode.get().startswith("Praise") else "Worship"

        field("Presentation style", mode, ["Praise – energetic", "Worship – atmospheric"])
        field("Background color (hex, e.g. #081326)", bg)
        # Only effects that belong to the chosen presentation style are offered.
        if effect.get() not in effects_for_mode(current_mode_name()):
            effect.set(DEFAULT_EFFECT_BY_MODE[current_mode_name()])
        effect_search = tk.StringVar()
        search_entry = field("Search effects (type part of a name, e.g. fire, gold, ocean)", effect_search)
        match_label = tk.Label(content, text="", bg=BG, fg=MUTED, anchor="w", font=(UI_FONT, 8))
        match_label.pack(fill="x", padx=16)
        effect_combo = field("Moving background effect", effect, effects_for_mode(current_mode_name()))

        # Optional: use a video or animated GIF/WebP from this computer as the moving background.
        bgmedia = tk.StringVar(value=self.lyrics_style.get("bg_media", ""))
        media_row = tk.Frame(content, bg=BG)
        media_row.pack(fill="x", padx=16, pady=(8, 0))
        tk.Label(media_row, text="Or use your own file (video / GIF)", bg=BG, fg=FG).pack(side="left")
        media_name = tk.Label(media_row, bg=BG, fg=MUTED, anchor="e")
        media_name.pack(side="left", fill="x", expand=True, padx=6)

        def show_media_name(*_args):
            path = bgmedia.get()
            media_name.configure(text=os.path.basename(path) if path else "none chosen")
            media_hint.configure(text=("Your file replaces the effect selected above."
                                       if path else "Pick a file to use instead of the built-in effect."))

        def browse_media():
            start = os.path.dirname(bgmedia.get()) if bgmedia.get() else ""
            path = filedialog.askopenfilename(
                parent=win, title="Choose a moving background", initialdir=start or None,
                filetypes=[("Videos and animations",
                            "*.mp4 *.m4v *.mov *.wmv *.avi *.mpg *.mpeg *.mkv *.webm *.gif *.webp"),
                           ("All files", "*.*")])
            if path:
                bgmedia.set(path)

        self.btn(media_row, "Clear", lambda: bgmedia.set(""), small=True).pack(side="right", padx=(4, 0))
        self.btn(media_row, "Browse…", browse_media, small=True).pack(side="right")
        media_hint = tk.Label(content, text="", bg=BG, fg=MUTED, anchor="w", font=(UI_FONT, 8))
        media_hint.pack(fill="x", padx=16)
        bgmedia.trace_add("write", show_media_name)
        show_media_name()

        def refresh_effect_list(*_args):
            query = effect_search.get().strip().lower()
            names = effects_for_mode(current_mode_name())
            shown = [n for n in names if query in n.lower()] if query else names
            effect_combo.configure(values=shown)
            if query:
                match_label.configure(text=(f"{len(shown)} match(es) – press Enter to pick the first, "
                                            f"or open the list below" if shown else "No matching effect"))
            else:
                match_label.configure(text=f"{len(names)} {current_mode_name()} effects")
            return shown

        def pick_first_match(_event=None):
            shown = refresh_effect_list()
            if shown:
                bgmedia.set("")          # choosing a built-in effect replaces the browsed file
                effect.set(shown[0])
                load_bg_profile(shown[0])
            return "break"

        def on_mode_change(*_args):
            refresh_effect_list()
            names = effects_for_mode(current_mode_name())
            if effect.get() not in names:
                new_effect = DEFAULT_EFFECT_BY_MODE[current_mode_name()]
                effect.set(new_effect)
                load_bg_profile(new_effect)

        search_entry.bind("<Return>", pick_first_match)
        effect_search.trace_add("write", refresh_effect_list)
        mode.trace_add("write", on_mode_change)
        refresh_effect_list()
        field("Lyrics text color", fg)
        field("Song title color", titlec)
        field("Font size", size)

        # Offer the installed Windows font families, like the font picker in Word.
        try:
            font_families = sorted(
                {name for name in tkfont.families(self.root) if name and not name.startswith("@")},
                key=str.casefold,
            )
        except Exception:
            font_families = ["Arial", "Calibri", "Cambria", "Georgia", "Segoe UI", "Times New Roman", "Verdana"]
        if font.get() and font.get() not in font_families:
            font_families.insert(0, font.get())
        font_combo = field("Font family", font, font_families)
        font_combo.configure(height=18)

        # Each selected background effect owns an independent adjustment profile.
        adjustments = tk.LabelFrame(content, text="Background Visual Adjustments",
                                    bg=BG, fg=FG, padx=10, pady=6)
        adjustments.pack(fill="x", padx=16, pady=(12, 8))

        adjustment_defaults = {
            "brightness": 100, "contrast": 100, "saturation": 100,
            "softness": 0, "effect_opacity": 100, "motion_speed": 100,
        }
        bg_profiles = self.lyrics_style.setdefault("background_effect_profiles", {})
        initial_bg_effect = effect.get()
        current_bg_effect = [initial_bg_effect]
        def bg_profile(effect_name):
            profile = bg_profiles.setdefault(effect_name, {})
            legacy_values = {
                k: self.lyrics_style.get(k, v) for k, v in adjustment_defaults.items()
            } if effect_name == initial_bg_effect else adjustment_defaults
            return {k: profile.get(k, legacy_values.get(k, v))
                    for k, v in adjustment_defaults.items()}
        adjustment_vars = {k: tk.DoubleVar(value=self.lyrics_style.get(k, adjustment_defaults[k]))
                           for k in adjustment_defaults}
        adjustment_specs = [
            ("Brightness", "brightness", 0, 200, "100 = normal"),
            ("Contrast", "contrast", 0, 200, "100 = normal"),
            ("Saturation", "saturation", 0, 200, "100 = normal"),
            ("Softness / Blur", "softness", 0, 100, "0 = sharp"),
            ("Background opacity", "effect_opacity", 0, 100, "100 = full"),
            ("Motion speed", "motion_speed", 25, 200, "100 = normal"),
        ]
        def save_bg_profile():
            bg_profiles[current_bg_effect[0]] = {k: int(v.get()) for k, v in adjustment_vars.items()}
        def load_bg_profile(effect_name):
            save_bg_profile()
            current_bg_effect[0] = effect_name
            profile = bg_profile(effect_name)
            for key, var in adjustment_vars.items():
                var.set(profile[key])
        def effect_chosen(_e=None):
            bgmedia.set("")              # choosing a built-in effect replaces the browsed file
            load_bg_profile(effect.get())
        effect_combo.bind("<<ComboboxSelected>>", effect_chosen)
        for label_text, key, low, high, hint in adjustment_specs:
            line = tk.Frame(adjustments, bg=BG)
            line.pack(fill="x", pady=2)
            tk.Label(line, text=label_text, bg=BG, fg=FG, width=19, anchor="w").pack(side="left")
            value_label = tk.Label(line, textvariable=adjustment_vars[key], bg=BG, fg=MUTED, width=5)
            value_label.pack(side="right")
            tk.Scale(line, variable=adjustment_vars[key], from_=low, to=high,
                     orient="horizontal", showvalue=False, resolution=1, bg=BG, fg=FG,
                     troughcolor=INPUT, highlightthickness=0, length=230).pack(
                         side="right", fill="x", expand=True, padx=6)
            tk.Label(adjustments, text=hint, bg=BG, fg=MUTED,
                     font=(UI_FONT, 8)).pack(anchor="w", padx=(2, 0))
        def reset_bg_defaults():
            for key, value in adjustment_defaults.items():
                adjustment_vars[key].set(value)
            save_bg_profile()
        self.btn(adjustments, "Default Settings", reset_bg_defaults, small=True).pack(
            anchor="e", pady=(5, 0))

        # Each entrance and exit effect stores its own timing and direction values.
        lyric_anim = tk.LabelFrame(content, text="Lyrics Animation & Timing",
                                   bg=BG, fg=FG, padx=10, pady=8)
        lyric_anim.pack(fill="x", padx=16, pady=(8, 12))
        in_effect_var = tk.StringVar(value=self.lyrics_style.get("lyrics_in_effect", "Fade In"))
        out_effect_var = tk.StringVar(value=self.lyrics_style.get("lyrics_out_effect", "Fade Out"))
        direction_var = tk.StringVar(value=self.lyrics_style.get("lyrics_direction", "Left"))
        anim_defaults = {"lyrics_in_duration": 650, "lyrics_out_duration": 350,
                         "lyrics_in_delay": 0, "lyrics_out_delay": 0}
        anim_vars = {k: tk.IntVar(value=int(self.lyrics_style.get(k, v)))
                     for k, v in anim_defaults.items()}
        in_profiles = self.lyrics_style.setdefault("entrance_effect_profiles", {})
        out_profiles = self.lyrics_style.setdefault("exit_effect_profiles", {})
        active_in = [in_effect_var.get()]
        active_out = [out_effect_var.get()]
        def save_anim_profile(profiles, name, keys):
            profiles[name] = {k: int(anim_vars[k].get()) for k in keys}
            if name == active_in[0]:
                profiles[name]["direction"] = direction_var.get()
        def load_anim_profile(profiles, name, keys, active):
            save_anim_profile(profiles, active[0], keys)
            active[0] = name
            p = profiles.get(name, {})
            for key in keys:
                anim_vars[key].set(int(p.get(key, anim_defaults[key])))
            if "direction" in p:
                direction_var.set(p["direction"])
        in_keys = ("lyrics_in_duration", "lyrics_in_delay")
        out_keys = ("lyrics_out_duration", "lyrics_out_delay")
        anim_grid = tk.Frame(lyric_anim, bg=BG)
        anim_grid.pack(fill="x")
        anim_grid.columnconfigure(0, weight=1)
        anim_grid.columnconfigure(1, weight=1)
        def anim_choice(parent, label, variable, values, row, col, callback=None):
            cell = tk.Frame(parent, bg=BG)
            cell.grid(row=row, column=col, sticky="ew", padx=5, pady=5)
            tk.Label(cell, text=label, bg=BG, fg=FG).pack(anchor="w")
            combo = ttk.Combobox(cell, textvariable=variable, values=values, state="readonly")
            combo.pack(fill="x", pady=(3, 0))
            if callback:
                combo.bind("<<ComboboxSelected>>", callback)
            return combo
        anim_choice(anim_grid, "Entrance (In) effect", in_effect_var,
                    ["None"] + LYRICS_ENTRANCE_EFFECTS, 0, 0,
                    lambda _e: load_anim_profile(in_profiles, in_effect_var.get(), in_keys, active_in))
        anim_choice(anim_grid, "Exit (Out) effect", out_effect_var,
                    ["None"] + LYRICS_EXIT_EFFECTS, 0, 1,
                    lambda _e: load_anim_profile(out_profiles, out_effect_var.get(), out_keys, active_out))
        anim_choice(anim_grid, "Movement direction", direction_var,
                    ["None", "Left", "Right", "Top", "Bottom"], 1, 0)
        timing_specs = [
            ("Entrance duration (ms)", "lyrics_in_duration", 80, 10000),
            ("Exit duration (ms)", "lyrics_out_duration", 80, 10000),
            ("Delay before entrance (ms)", "lyrics_in_delay", 0, 10000),
            ("Delay before exit (ms)", "lyrics_out_delay", 0, 10000),
        ]
        for idx, (label_text, key, low, high) in enumerate(timing_specs):
            cell = tk.Frame(anim_grid, bg=BG)
            cell.grid(row=2+idx//2, column=idx%2, sticky="ew", padx=5, pady=5)
            tk.Label(cell, text=label_text, bg=BG, fg=FG).pack(anchor="w")
            tk.Spinbox(cell, from_=low, to=high, increment=50, textvariable=anim_vars[key],
                       bg=INPUT, fg=FG, insertbackground=FG, buttonbackground=CARD,
                       relief="flat", width=10).pack(anchor="w", fill="x", pady=(3,0))
        def reset_anim_defaults():
            in_effect_var.set("Fade In")
            out_effect_var.set("Fade Out")
            active_in[0], active_out[0] = "Fade In", "Fade Out"
            for key, value in anim_defaults.items():
                anim_vars[key].set(value)
            direction_var.set("Left")
            if auto_transition_var.get():
                toggle_auto_transition()
            save_anim_profile(in_profiles, active_in[0], in_keys)
            save_anim_profile(out_profiles, active_out[0], out_keys)
        anim_footer = tk.Frame(lyric_anim, bg=BG)
        anim_footer.pack(fill="x", pady=(5, 0))
        auto_transition_var = tk.BooleanVar(value=bool(self.lyrics_style.get("auto_transition", False)))
        def toggle_auto_transition():
            enabled = not auto_transition_var.get()
            auto_transition_var.set(enabled)
            self.lyrics_style["auto_transition"] = enabled
            auto_transition_btn.configure(text=("Auto Transition: ON" if enabled else "Auto Transition"),
                                          bg=(ACCENT if enabled else BTN), fg=(ON_ACCENT if enabled else FG))
            self.refresh_lyrics_display()
            self.draw_lyrics_manager_preview()
        auto_transition_btn = self.btn(anim_footer,
            "Auto Transition: ON" if auto_transition_var.get() else "Auto Transition",
            toggle_auto_transition, small=True, primary=auto_transition_var.get())
        auto_transition_btn.pack(side="right", padx=(5, 0))
        self.btn(anim_footer, "Default Settings", reset_anim_defaults, small=True).pack(side="right")

        # Quick colour picker inspired by the uploaded colour-wheel reference.
        color_tools = tk.LabelFrame(content, text="Color Palette & Suggestions",
                                    bg=BG, fg=FG, padx=10, pady=8)
        color_tools.pack(fill="x", padx=16, pady=(2, 8))
        color_target = tk.StringVar(value="Lyrics text")
        target_row = tk.Frame(color_tools, bg=BG)
        target_row.pack(fill="x")
        tk.Label(target_row, text="Apply palette to:", bg=BG, fg=FG).pack(side="left")
        ttk.Combobox(target_row, textvariable=color_target,
                     values=["Background", "Lyrics text", "Song title"],
                     state="readonly", width=18).pack(side="left", padx=8)
        palette_colors = [
            "#FFFFFF", "#F5F5F5", "#DCE6F1", "#B8D8F0", "#6FA8DC", "#1C4587",
            "#000000", "#333333", "#666666", "#999999", "#CCCCCC", "#E6E6E6",
            "#FFF2CC", "#FFD966", "#F6B26B", "#E69138", "#CC0000", "#990000",
            "#F4CCCC", "#EA9999", "#E06666", "#FF00FF", "#C27BA0", "#741B47",
            "#D9D2E9", "#B4A7D6", "#8E7CC3", "#674EA7", "#351C75", "#20124D",
            "#D9EAD3", "#B6D7A8", "#93C47D", "#6AA84F", "#38761D", "#274E13",
            "#D0E0E3", "#A2C4C9", "#76A5AF", "#45818E", "#134F5C", "#0C343D",
            "#CFE2F3", "#9FC5E8", "#6D9EEB", "#3C78D8", "#1155CC", "#073763",
        ]
        swatches = tk.Frame(color_tools, bg=BG)
        swatches.pack(fill="x", pady=5)
        def set_target_color(value):
            if color_target.get() == "Background":
                bg.set(value)
            elif color_target.get() == "Song title":
                titlec.set(value)
            else:
                fg.set(value)
        for i, color_value in enumerate(palette_colors):
            tk.Button(swatches, bg=color_value, activebackground=color_value,
                      relief="flat", width=2, height=1, bd=1,
                      command=lambda c=color_value: set_target_color(c)).grid(
                          row=i//12, column=i%12, padx=2, pady=2, sticky="nsew")
        def choose_custom_color():
            from tkinter import colorchooser
            current = bg.get() if color_target.get() == "Background" else (
                titlec.get() if color_target.get() == "Song title" else fg.get())
            chosen = colorchooser.askcolor(color=current, parent=win, title="Choose a custom color")
            if chosen and chosen[1]:
                set_target_color(chosen[1].upper())
        self.btn(target_row, "Custom color…", choose_custom_color, small=True).pack(side="left", padx=8)

        suggestion_label = tk.Label(color_tools, text="Choose a color to see complementary suggestions.",
                                    bg=BG, fg=MUTED, anchor="w")
        suggestion_label.pack(fill="x", pady=(3, 2))
        suggestion_swatches = tk.Frame(color_tools, bg=BG)
        suggestion_swatches.pack(fill="x")
        def suggest_colors():
            import colorsys
            try:
                chosen = bg.get().strip() if color_target.get() == "Background" else fg.get().strip()
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", chosen):
                    return
                r, g, b = [int(chosen[i:i+2], 16)/255 for i in (1,3,5)]
                h, s, v = colorsys.rgb_to_hsv(r,g,b)
                candidates = []
                for offset, label in ((.5, "Complement"), (1/3, "Triad 1"), (2/3, "Triad 2"),
                                      (.0833, "Analogous 1"), (.9167, "Analogous 2")):
                    rr, gg, bb = colorsys.hsv_to_rgb((h+offset)%1, max(.35,s), max(.45,v))
                    candidates.append((label, "#{:02X}{:02X}{:02X}".format(int(rr*255),int(gg*255),int(bb*255))))
                for child in suggestion_swatches.winfo_children():
                    child.destroy()
                suggestion_label.configure(text=f"Suggestions based on {chosen}: click a swatch to apply it")
                for label, value in candidates:
                    cell=tk.Frame(suggestion_swatches,bg=BG)
                    cell.pack(side="left", padx=3)
                    tk.Button(cell,bg=value,activebackground=value,relief="flat",width=4,
                              command=lambda c=value:set_target_color(c)).pack()
                    tk.Label(cell,text=label,bg=BG,fg=MUTED,font=(UI_FONT,7)).pack()
            except Exception:
                pass
        self.btn(color_tools, "Suggest complementary colors", suggest_colors, small=True).pack(
            anchor="w", pady=(3, 0))

        # Fast font-size presets plus editable numeric size.
        size_row = tk.Frame(content, bg=BG)
        size_row.pack(fill="x", padx=16, pady=(0, 8))
        tk.Label(size_row, text="Font size presets:", bg=BG, fg=FG).pack(side="left")
        ttk.Combobox(size_row, values=["24", "28", "32", "36", "40", "44", "48", "52",
                                       "56", "60", "64", "72", "80", "96", "120"],
                     textvariable=size, width=8).pack(side="left", padx=8)
        row = tk.Frame(content, bg=BG)
        row.pack(fill="x", padx=16, pady=12)
        tk.Label(row, text="Custom background image", bg=BG, fg=FG).pack(side="left")
        tk.Label(row, textvariable=img, bg=BG, fg=MUTED, width=24, anchor="e").pack(side="left", padx=4)

        def choose():
            path = filedialog.askopenfilename(
                parent=win, title="Choose background image",
                filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.gif")],
            )
            if path:
                img.set(path)

        self.btn(row, "Browse…", choose, small=True).pack(side="right")

        footer = tk.Frame(win, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        footer.pack(side="bottom", fill="x")

        def sync_live_preview(*_args):
            """Reflect uncommitted dialog values in both preview and active display."""
            try:
                n = int(size.get())
                if not 18 <= n <= 120:
                    return
                candidate = dict(self.lyrics_style)
                candidate.update(
                    mode="Praise" if mode.get().startswith("Praise") else "Worship",
                    background=bg.get().strip(), effect=effect.get(),
                    text_color=fg.get().strip(), title_color=titlec.get().strip(),
                    font_size=n, font=font.get().strip() or "Segoe UI", image=img.get(),
                    bg_media=bgmedia.get(),
                    **{key: int(value.get()) for key, value in adjustment_vars.items()},
                    lyrics_in_effect=in_effect_var.get(), lyrics_out_effect=out_effect_var.get(),
                    lyrics_direction=direction_var.get(), auto_transition=auto_transition_var.get(),
                    **{key: int(value.get()) for key, value in anim_vars.items()},
                )
                self.lyrics_style.update(candidate)
                self.refresh_lyrics_display()
                self.draw_lyrics_manager_preview()
            except (ValueError, tk.TclError):
                pass

        # Trace every editable setting so changes are visible immediately without
        # writing lyrics_style.json. Apply remains the explicit save-to-disk action.
        live_vars = [mode, bg, effect, fg, titlec, size, font, img, bgmedia,
                     in_effect_var, out_effect_var, direction_var, auto_transition_var,
                     *adjustment_vars.values(), *anim_vars.values()]
        for live_var in live_vars:
            live_var.trace_add("write", sync_live_preview)

        def apply(target="default"):
            try:
                n = int(size.get())
                if not 18 <= n <= 120:
                    raise ValueError("Font size must be between 18 and 120.")
                for color in (bg.get(), fg.get(), titlec.get()):
                    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color.strip()):
                        raise ValueError("Colors must use the #RRGGBB format.")
                if img.get() and not os.path.isfile(img.get()):
                    raise ValueError("The selected background image could not be found.")
                if bgmedia.get() and not os.path.isfile(bgmedia.get()):
                    raise ValueError("The selected moving background file could not be found.")
                chosen_mode = "Praise" if mode.get().startswith("Praise") else "Worship"
                save_bg_profile()
                save_anim_profile(in_profiles, active_in[0], in_keys)
                save_anim_profile(out_profiles, active_out[0], out_keys)
                self.lyrics_style.update(
                    mode=chosen_mode, background=bg.get().strip(), effect=effect.get(),
                    text_color=fg.get().strip(), title_color=titlec.get().strip(),
                    font_size=n, font=font.get().strip() or "Segoe UI", image=img.get(),
                    bg_media=bgmedia.get(),
                    **{key: int(value.get()) for key, value in adjustment_vars.items()},
                    lyrics_in_effect=in_effect_var.get(),
                    lyrics_out_effect=out_effect_var.get(),
                    lyrics_direction=direction_var.get(),
                    auto_transition=auto_transition_var.get(),
                    **{key: int(value.get()) for key, value in anim_vars.items()},
                )
                chosen_bg = {k: self.lyrics_style[k] for k in SONG_BG_KEYS if k in self.lyrics_style}
                if target == "all":
                    own = [(x, x["bg"]) for x in self.lyrics_songs if "bg" in x]
                    for x, _ in own:
                        del x["bg"]
                    if not self.save_lyrics():
                        for x, value in own:
                            x["bg"] = value
                        return
                    self._default_bg = chosen_bg
                elif song is not None and target == "song":
                    previous = song.get("bg")
                    song["bg"] = chosen_bg
                    if not self.save_lyrics():
                        if previous is None:
                            song.pop("bg", None)
                        else:
                            song["bg"] = previous
                        return
                    self.lyrics_style.update(self._default_bg)   # the default stays as it was
                else:
                    self._default_bg = chosen_bg
                    if song is not None:
                        song.pop("bg", None)
                        if not self.save_lyrics():
                            return
                LYRICS_STYLE_FILE.parent.mkdir(parents=True, exist_ok=True)
                tmp = LYRICS_STYLE_FILE.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(self.lyrics_style, indent=2), encoding="utf-8")
                tmp.replace(LYRICS_STYLE_FILE)
                saved[0] = True
                win.destroy()          # redraws the display and preview with the saved choice
            except ValueError as exc:
                messagebox.showwarning("Background settings", str(exc), parent=win)
            except Exception as exc:
                messagebox.showerror("Background settings", f"Could not apply settings: {exc}", parent=win)

        def apply_all():
            if messagebox.askyesno("Apply to all songs", "Use this background and these effects for ALL songs?\n\n"
                                   "Songs lose their own backgrounds.", parent=win):
                apply("all")

        self.btn(footer, "Apply to all songs", apply_all).pack(side="top", fill="x", padx=14, pady=(9, 0))
        self.btn(footer, "Cancel", win.destroy).pack(side="right", padx=(4, 14), pady=9)
        if song:
            self.btn(footer, "Apply to this song", lambda: apply("song"), primary=True).pack(side="right", padx=4, pady=9)
        else:
            self.btn(footer, "Apply background & effects", apply, primary=True).pack(side="right", padx=4, pady=9)

    def lyrics_options(self):
        """The choices in Background & Effects, for the remote page."""
        fonts = sorted({n for n in tkfont.families(self.root) if n and not n.startswith("@")}, key=str.casefold)
        return {"effects": {m: effects_for_mode(m) for m in ("Praise", "Worship")},
                "mode_defaults": DEFAULT_EFFECT_BY_MODE, "fonts": fonts,
                "in_effects": ["None"] + LYRICS_ENTRANCE_EFFECTS, "out_effects": ["None"] + LYRICS_EXIT_EFFECTS,
                "bg_keys": list(SONG_BG_KEYS), "style_file": LYRICS_STYLE_FILE}

    def refresh_lyrics_display(self):
        for d in self.windows.values():
            if d.mode=="lyrics":
                d.arg["style"] = self.style_for(d.arg.get("song"))
                d.draw_lyrics()

    def present_selected_lyrics(self):
        i=self.selected_lyric_index()
        if i is None: return
        song=self.lyrics_songs[i]
        pages=[x.strip() for x in re.split(r"\n\s*\n",song.get("lyrics", "").strip()) if x.strip()]
        if not pages: pages=[song.get("lyrics","")]
        self.lyrics_page=0
        self.show(self.lyrics_target,"lyrics",{"title":song.get("title","Song"),"pages":pages,"song":song,"style":self.style_for(song)})
        self.draw_lyrics_manager_preview()

    def lyrics_step(self, delta):
        active=[d for d in self.windows.values() if d.mode=="lyrics"]
        # Use the live presentation page count when presenting; otherwise navigate
        # the selected song in the library preview so Next/Previous are never inert.
        if active:
            total=len(active[0].arg.get("pages",[]))
        else:
            idx=self.selected_lyric_index() if getattr(self,"lyrics_manager",None) else None
            if idx is None:
                return
            song=self.lyrics_songs[idx]
            total=len([x for x in re.split(r"\n\s*\n",song.get("lyrics","").strip()) if x.strip()])
        if total <= 0:
            return
        self.lyrics_page=max(0,min(total-1,self.lyrics_page+delta))
        for display in active:
            display.lyrics_page=self.lyrics_page
            display.draw_lyrics()
        try:
            if self.lyrics_manager and self.lyrics_manager.winfo_exists():
                self.draw_lyrics_manager_preview()
        except Exception:
            pass

    def apply_lyrics_layout(self):
        p = self.lyrics_parts
        panes, get = p["panes"], self.settings.get
        layout, narrow = get("lyrics_layout"), p["narrow"]
        for name in panes.panes():
            panes.forget(name)
        songs = [p["songs"]] if get("lyrics_show_songs") else []
        slides = [p["slides"]] if get("lyrics_show_slides") else []
        panes.update_idletasks()
        width, height = max(panes.winfo_width(), 700), max(panes.winfo_height(), 450)
        if layout == "stacked" and not narrow:
            # a second, sideways split under the preview for songs and slides
            if "under" not in p:
                p["under"] = tk.PanedWindow(panes, orient="horizontal", bg=BG, bd=0, sashwidth=8)
            under = p["under"]
            for name in under.panes():
                under.forget(name)
            panes.configure(orient="vertical")
            panes.add(p["preview"], minsize=200, height=int(height * .45), stretch="always")
            if songs or slides:
                panes.add(under, minsize=150, stretch="always")
                for part in songs + slides:
                    under.add(part, minsize=200, stretch="always")
                    part.lift(under)
        else:
            panes.configure(orient="vertical" if narrow else "horizontal")
            order = (slides + [p["preview"]] + songs if layout == "songs_right" and not narrow
                     else songs + [p["preview"]] + slides)
            for part in order:
                if part is p["preview"]:
                    panes.add(part, minsize=200 if narrow else 360, stretch="always")
                elif narrow:
                    panes.add(part, minsize=120, height=int(height * .3), stretch="never")
                else:
                    panes.add(part, minsize=220, width=max(220, min(340, int(width * .28))), stretch="never")
                part.lift()
        if get("lyrics_show_stage"):
            p["stage"].pack(fill="x", padx=12, pady=(0, 8), side="bottom", before=p["controls"])
        else:
            p["stage"].pack_forget()

    def customize_lyrics_layout(self):
        old = getattr(self, "lyrics_customize", None)
        if old is not None and old.winfo_exists():
            old.lift()
            return
        d = self.lyrics_customize = tk.Toplevel(self.lyrics_manager)
        d.title("Customize Lyrics Layout")
        d.configure(bg=CARD, padx=16, pady=12)
        d.transient(self.lyrics_manager)
        d.resizable(False, False)
        look = dict(bg=CARD, fg=FG, selectcolor=INPUT, activebackground=CARD, activeforeground=FG, anchor="w")
        keys = ("lyrics_layout", "lyrics_show_songs", "lyrics_show_slides", "lyrics_show_stage")
        values = {k: (tk.StringVar if k == "lyrics_layout" else tk.BooleanVar)(d, value=self.settings.get(k))
                  for k in keys}

        def changed():                  # applied and saved at once, like the dashboard's Customize
            for k, var in values.items():
                self.settings.set(k, var.get())
            self.apply_lyrics_layout()
            error = self.settings.save()
            if error:
                messagebox.showwarning("Customize", f"The layout could not be saved:\n{error}", parent=d)

        def heading(text):
            tk.Label(d, text=text, bg=CARD, fg=MUTED, font=(UI_FONT, 9, "bold")).pack(anchor="w", pady=(8, 2))

        def reset():
            for k, var in values.items():
                var.set(DEFAULT_SETTINGS[k])
            changed()

        heading("LAYOUT")
        for value, text in self.LYRICS_LAYOUTS:
            tk.Radiobutton(d, text=text, value=value, variable=values[keys[0]], command=changed, **look).pack(fill="x")
        heading("SHOW")
        for key, text in zip(keys[1:], ("Song list", "All slides (click to jump)", "Stage screen controls")):
            tk.Checkbutton(d, text=text, variable=values[key], command=changed, **look).pack(fill="x")
        tk.Label(d, text="Drag the dividers to resize the panels.", bg=CARD, fg=MUTED).pack(anchor="w", pady=8)
        self.btn(d, "Reset to default", reset, small=True).pack(side="left")
        self.btn(d, "Done", d.destroy, small=True, primary=True).pack(side="right")
