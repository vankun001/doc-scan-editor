(() => {
  "use strict";

  const state = {
    doc: null,            // { docId, filename, docType, pages, blocks }
    fonts: [],            // [{ id, label, category, variants }]
    currentPage: 0,
    selectedBlockId: null,
    hoveredBlockId: null,
    mode: "select",       // 'select' | 'region' | 'add'
    showBoxes: true,
    showOriginal: false,
    serverPreviewImg: null,
    zoom: 1.0,
    filter: "all",        // 'all' | 'edited'
    searchQuery: "",
    baseImage: null,      // HTMLImageElement for current page
    // Interaction flags
    draggingBlock: false,
    dragStart: null,
    dragInitialOffset: null,
    drawingRegion: false,
    regionStart: null,
    regionCurrent: null,
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);
  const els = {
    welcomeView: $("welcome-view"),
    workspaceView: $("workspace-view"),
    editorTools: $("editor-tools"),
    exportActions: $("export-actions"),
    docFilename: $("doc-filename"),
    fileInput: $("file-input"),
    ocrLang: $("ocr-lang"),
    dropzone: $("dropzone"),
    brandHome: $("brand-home"),
    btnSamplePdf: $("btn-sample-pdf"),
    btnSampleImg: $("btn-sample-img"),
    btnCompare: $("btn-compare"),
    btnBoxes: $("btn-boxes"),
    zoomOut: $("zoom-out"),
    zoomIn: $("zoom-in"),
    zoomFit: $("zoom-fit"),
    zoomLabel: $("zoom-label"),
    btnExportPng: $("btn-export-png"),
    btnExportPdf: $("btn-export-pdf"),
    pagesSection: $("pages-section"),
    pageCounter: $("page-counter"),
    pageList: $("page-list"),
    blockCount: $("block-count"),
    editedCount: $("edited-count"),
    blockSearch: $("block-search"),
    blockList: $("block-list"),
    btnRescanOcr: $("btn-rescan-ocr"),
    btnAutoDeskew: $("btn-auto-deskew"),
    btnRotCcw: $("btn-rot-ccw"),
    btnRotCw: $("btn-rot-cw"),
    pageAngleSlider: $("page-angle-slider"),
    pageAngleVal: $("page-angle-val"),
    btnApplyAngle: $("btn-apply-angle"),
    stageScroll: $("stage-scroll"),
    canvasStack: $("canvas-stack"),
    baseCanvas: $("base-canvas"),
    overlayCanvas: $("overlay-canvas"),
    regionMarquee: $("region-marquee"),
    stageHint: $("stage-hint"),
    inspectorEmpty: $("inspector-empty"),
    inspectorContent: $("inspector-content"),
    styleMatchMeta: $("style-match-meta"),
    detectedFontPill: $("detected-font-pill"),
    btnRevertBlock: $("btn-revert-block"),
    editText: $("edit-text"),
    editFontFamily: $("edit-font-family"),
    editFontSize: $("edit-font-size"),
    sizeDec: $("size-dec"),
    sizeInc: $("size-inc"),
    editColor: $("edit-color"),
    editColorHex: $("edit-color-hex"),
    toggleBold: $("toggle-bold"),
    toggleItalic: $("toggle-italic"),
    toggleUnderline: $("toggle-underline"),
    editLetterSpacing: $("edit-letter-spacing"),
    valSpacing: $("val-spacing"),
    editLineHeight: $("edit-line-height"),
    valLineHeight: $("val-line-height"),
    editBgMode: $("edit-bg-mode"),
    editBgColor: $("edit-bg-color"),
    editBgHex: $("edit-bg-hex"),
    editOpacity: $("edit-opacity"),
    valOpacity: $("val-opacity"),
    editOffsetX: $("edit-offset-x"),
    editOffsetY: $("edit-offset-y"),
    editRotation: $("edit-rotation"),
    valRotation: $("val-rotation"),
    btnRenderPreview: $("btn-render-preview"),
    btnDeleteBlock: $("btn-delete-block"),
    loadingOverlay: $("loading-overlay"),
    loadingText: $("loading-text"),
    toast: $("toast"),
  };

  let toastTimer = null;
  function showToast(msg, opts = {}) {
    const {
      isError = false,
      duration = 3500,
      actionLabel = null,
      actionHref = null,
      actionDownload = null,
    } = opts;
    els.toast.innerHTML = "";
    const textSpan = document.createElement("span");
    textSpan.textContent = msg;
    els.toast.appendChild(textSpan);

    if (actionLabel && actionHref) {
      const link = document.createElement("a");
      link.href = actionHref;
      link.textContent = actionLabel;
      link.className = "toast-action";
      if (actionDownload) link.download = actionDownload;
      link.rel = "noopener";
      els.toast.appendChild(link);
    }

    els.toast.classList.toggle("toast-error", Boolean(isError));
    els.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.add("hidden"), duration);
  }

  function setLoading(active, text = "Đang xử lý...") {
    els.loadingText.textContent = text;
    els.loadingOverlay.classList.toggle("hidden", !active);
  }

  // Load available server TrueType fonts & register @font-face for exact WYSIWYG
  async function loadFonts() {
    try {
      const res = await fetch("/api/fonts");
      const data = await res.json();
      state.fonts = data.fonts || [];

      const styleEl = document.createElement("style");
      let css = "";
      els.editFontFamily.innerHTML = "";

      for (const f of state.fonts) {
        const opt = document.createElement("option");
        opt.value = f.id;
        opt.textContent = f.label;
        els.editFontFamily.appendChild(opt);

        const combos = [
          { bold: false, italic: false, weight: 400, style: "normal" },
          { bold: true, italic: false, weight: 700, style: "normal" },
          { bold: false, italic: true, weight: 400, style: "italic" },
          { bold: true, italic: true, weight: 700, style: "italic" },
        ];
        for (const c of combos) {
          const url = `/api/fonts/file?family=${encodeURIComponent(f.id)}&bold=${c.bold}&italic=${c.italic}`;
          css += `
@font-face {
  font-family: "${f.id}";
  src: url("${url}") format("truetype");
  font-weight: ${c.weight};
  font-style: ${c.style};
  font-display: swap;
}`;
        }
      }
      styleEl.textContent = css;
      document.head.appendChild(styleEl);
    } catch (err) {
      console.error("Failed to load fonts:", err);
    }
  }

  // Helpers to access current page & blocks
  function getPageMeta() {
    if (!state.doc) return null;
    return state.doc.pages[state.currentPage] || null;
  }

  function getPageBlocks() {
    if (!state.doc) return [];
    return state.doc.blocks.filter((b) => b.page === state.currentPage);
  }

  function getSelectedBlock() {
    if (!state.doc || !state.selectedBlockId) return null;
    return state.doc.blocks.find((b) => b.id === state.selectedBlockId) || null;
  }

  // Upload or open sample document
  async function uploadFile(file) {
    if (!file) return;
    setLoading(true, `Đang quét "${file.name}" và nhận diện mẫu chữ...`);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("lang", els.ocrLang.value);
      const res = await fetch("/api/documents/upload", { method: "POST", body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: "Lỗi tải file" }));
        throw new Error(err.detail || "Không thể xử lý tệp");
      }
      const doc = await res.json();
      openDocument(doc);
      showToast(`Đã quét xong ${doc.blocks.length} khối chữ trên ${doc.pages.length} trang.`);
    } catch (err) {
      showToast(err.message || "Có lỗi khi tải tài liệu");
    } finally {
      setLoading(false);
    }
  }

  async function loadSample(kind) {
    setLoading(true, kind === "pdf" ? "Đang tạo & trích xuất PDF mẫu..." : "Đang tạo & quét OCR ảnh mẫu...");
    try {
      const res = await fetch(`/api/documents/sample?kind=${kind}&lang=${encodeURIComponent(els.ocrLang.value)}`);
      if (!res.ok) throw new Error("Không thể tạo tài liệu mẫu");
      const doc = await res.json();
      openDocument(doc);
      showToast(
        kind === "pdf"
          ? `Đã mở PDF mẫu (${doc.blocks.length} khối chữ khớp font gốc).`
          : `Đã quét OCR ảnh mẫu (${doc.blocks.length} khối chữ).`
      );
    } catch (err) {
      showToast(err.message);
    } finally {
      setLoading(false);
    }
  }

  function openDocument(doc) {
    state.doc = doc;
    state.currentPage = 0;
    state.selectedBlockId = null;
    state.hoveredBlockId = null;
    state.serverPreviewImg = null;
    state.showOriginal = false;
    els.btnCompare.classList.remove("active-toggle");

    els.welcomeView.classList.add("hidden");
    els.workspaceView.classList.remove("hidden");
    els.editorTools.classList.remove("hidden");
    els.exportActions.classList.remove("hidden");
    els.docFilename.textContent = doc.filename;
    els.docFilename.classList.remove("hidden");

    renderPageStrip();
    loadCurrentPage(true);
  }

  function renderPageStrip() {
    if (!state.doc) return;
    const total = state.doc.pages.length;
    els.pagesSection.classList.toggle("hidden", total <= 1);
    els.pageCounter.textContent = `${state.currentPage + 1} / ${total}`;
    els.pageList.innerHTML = "";
    state.doc.pages.forEach((p, idx) => {
      const btn = document.createElement("button");
      btn.className = `page-pill${idx === state.currentPage ? " active" : ""}`;
      btn.textContent = `Trang ${idx + 1}`;
      btn.onclick = () => {
        if (state.currentPage === idx) return;
        state.currentPage = idx;
        state.selectedBlockId = null;
        state.serverPreviewImg = null;
        renderPageStrip();
        loadCurrentPage(true);
      };
      els.pageList.appendChild(btn);
    });
  }

  function loadCurrentPage(autoFit = false) {
    const pMeta = getPageMeta();
    if (!pMeta) return;

    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => {
      state.baseImage = img;
      if (autoFit) {
        fitToStage();
      } else {
        applyCanvasSizing();
        drawStage();
      }
      renderBlockList();
      syncInspector();
    };
    img.src = pMeta.imageUrl + "?t=" + Date.now();
  }

  function fitToStage() {
    if (!state.baseImage) return;
    const availW = Math.max(320, els.stageScroll.clientWidth - 64);
    const availH = Math.max(320, els.stageScroll.clientHeight - 80);
    const scaleW = availW / state.baseImage.width;
    const scaleH = availH / state.baseImage.height;
    state.zoom = Math.max(0.25, Math.min(1.15, Math.min(scaleW, scaleH)));
    applyCanvasSizing();
    drawStage();
  }

  function setZoom(newZoom) {
    state.zoom = Math.max(0.25, Math.min(2.5, newZoom));
    applyCanvasSizing();
    drawStage();
  }

  function applyCanvasSizing() {
    if (!state.baseImage) return;
    const w = state.baseImage.width;
    const h = state.baseImage.height;
    const dispW = Math.round(w * state.zoom);
    const dispH = Math.round(h * state.zoom);

    els.baseCanvas.width = w;
    els.baseCanvas.height = h;
    els.overlayCanvas.width = w;
    els.overlayCanvas.height = h;

    els.baseCanvas.style.width = `${dispW}px`;
    els.baseCanvas.style.height = `${dispH}px`;
    els.overlayCanvas.style.width = `${dispW}px`;
    els.overlayCanvas.style.height = `${dispH}px`;
    els.canvasStack.style.width = `${dispW}px`;
    els.canvasStack.style.height = `${dispH}px`;

    els.zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
  }

  function buildCanvasFont(blk) {
    const style = blk.italic ? "italic" : "normal";
    const weight = blk.bold ? "700" : "400";
    const size = Math.max(6, Number(blk.fontSize) || 16);
    const family = blk.fontFamily || "Liberation Sans";
    return `${style} ${weight} ${size}px "${family}", sans-serif`;
  }

  function drawStage() {
    if (!state.baseImage) return;
    const bCtx = els.baseCanvas.getContext("2d");
    const oCtx = els.overlayCanvas.getContext("2d");
    const W = els.baseCanvas.width;
    const H = els.baseCanvas.height;

    bCtx.clearRect(0, 0, W, H);
    if (!state.showOriginal && state.serverPreviewImg) {
      bCtx.drawImage(state.serverPreviewImg, 0, 0, W, H);
    } else {
      bCtx.drawImage(state.baseImage, 0, 0, W, H);
    }

    oCtx.clearRect(0, 0, W, H);
    if (state.showOriginal) return;

    const blocks = getPageBlocks();

    // If not showing server-rendered preview, draw live client-side preview of edited blocks
    if (!state.serverPreviewImg) {
      for (const blk of blocks) {
        const activeEdit = blk.modified || blk.deleted || blk.isCustom;
        if (!activeEdit) continue;

        const rotDeg = Number(blk.rotation) || 0;
        const rotRad = (rotDeg * Math.PI) / 180;
        const origCx = blk.x + blk.w / 2;
        const origCy = blk.y + blk.h / 2;

        // Erase original text area
        if (!blk.isCustom || blk.eraseOriginal) {
          if (blk.bgMode !== "transparent") {
            oCtx.save();
            if (Math.abs(rotDeg) > 0.05) {
              oCtx.translate(origCx, origCy);
              oCtx.rotate(rotRad);
              oCtx.translate(-origCx, -origCy);
            }
            oCtx.fillStyle = blk.bgColor || "#ffffff";
            const pad = 2;
            oCtx.fillRect(blk.x - pad, blk.y - pad, blk.w + pad * 2, blk.h + pad * 2);
            oCtx.restore();
          }
        }

        // Draw new text
        if (!blk.deleted && blk.text) {
          oCtx.save();
          const xBase = blk.x + (Number(blk.offsetX) || 0);
          const yBase = blk.y + (Number(blk.offsetY) || 0);
          if (Math.abs(rotDeg) > 0.05) {
            const cx = xBase + blk.w / 2;
            const cy = yBase + blk.h / 2;
            oCtx.translate(cx, cy);
            oCtx.rotate(rotRad);
            oCtx.translate(-cx, -cy);
          }

          oCtx.font = buildCanvasFont(blk);
          oCtx.fillStyle = blk.color || "#111111";
          oCtx.globalAlpha = blk.opacity != null ? blk.opacity : 1.0;
          oCtx.textBaseline = "top";

          const fontSize = Number(blk.fontSize) || 16;
          const lh = Number(blk.lineHeight) || 1.2;
          const ls = Number(blk.letterSpacing) || 0;
          const lines = String(blk.text).split("\n");

          lines.forEach((line, li) => {
            const ly = yBase + li * fontSize * lh;
            let lineW = 0;
            if (Math.abs(ls) < 0.05) {
              lineW = oCtx.measureText(line).width;
            } else {
              for (let i = 0; i < line.length; i++) {
                lineW += oCtx.measureText(line[i]).width + (i < line.length - 1 ? ls : 0);
              }
            }

            let lx = xBase;
            if (blk.align === "center") lx = xBase + (blk.w - lineW) / 2;
            else if (blk.align === "right") lx = xBase + (blk.w - lineW);

            if (Math.abs(ls) < 0.05) {
              oCtx.fillText(line, lx, ly);
            } else {
              let cx = lx;
              for (const ch of line) {
                oCtx.fillText(ch, cx, ly);
                cx += oCtx.measureText(ch).width + ls;
              }
            }

            if (blk.underline && lineW > 0) {
              oCtx.beginPath();
              oCtx.strokeStyle = blk.color || "#111111";
              oCtx.lineWidth = Math.max(1, fontSize / 14);
              const uy = ly + fontSize * 0.98;
              oCtx.moveTo(lx, uy);
              oCtx.lineTo(lx + lineW, uy);
              oCtx.stroke();
            }
          });
          oCtx.restore();
        }
      }
    }

    // Draw interactive bounding boxes
    for (const blk of blocks) {
      const isSelected = blk.id === state.selectedBlockId;
      const isHovered = blk.id === state.hoveredBlockId;
      const isEdited = blk.modified || blk.deleted || blk.isCustom;

      if (!state.showBoxes && !isSelected && !isHovered) continue;

      const bx = blk.x + (Number(blk.offsetX) || 0);
      const by = blk.y + (Number(blk.offsetY) || 0);

      oCtx.save();
      if (isSelected) {
        oCtx.strokeStyle = "#0f5c6e";
        oCtx.lineWidth = Math.max(2, 2 / state.zoom);
        oCtx.fillStyle = "rgba(15, 92, 110, 0.08)";
        oCtx.fillRect(bx - 2, by - 2, blk.w + 4, blk.h + 4);
        oCtx.strokeRect(bx - 2, by - 2, blk.w + 4, blk.h + 4);
      } else if (isHovered) {
        oCtx.strokeStyle = "rgba(15, 92, 110, 0.7)";
        oCtx.lineWidth = Math.max(1.5, 1.5 / state.zoom);
        oCtx.fillStyle = "rgba(15, 92, 110, 0.05)";
        oCtx.fillRect(bx - 1, by - 1, blk.w + 2, blk.h + 2);
        oCtx.strokeRect(bx - 1, by - 1, blk.w + 2, blk.h + 2);
      } else if (isEdited) {
        oCtx.strokeStyle = "rgba(180, 83, 9, 0.65)";
        oCtx.setLineDash([4, 3]);
        oCtx.lineWidth = Math.max(1, 1.2 / state.zoom);
        oCtx.strokeRect(bx - 1, by - 1, blk.w + 2, blk.h + 2);
      } else {
        oCtx.strokeStyle = "rgba(15, 92, 110, 0.25)";
        oCtx.lineWidth = Math.max(1, 1 / state.zoom);
        oCtx.strokeRect(blk.x, blk.y, blk.w, blk.h);
      }
      oCtx.restore();
    }
  }

  // Left sidebar block list
  function renderBlockList() {
    const blocks = getPageBlocks();
    const editedTotal = blocks.filter((b) => b.modified || b.deleted || b.isCustom).length;
    els.blockCount.textContent = String(blocks.length);
    els.editedCount.textContent = String(editedTotal);

    const q = state.searchQuery.trim().toLowerCase();
    const filtered = blocks.filter((b) => {
      if (state.filter === "edited" && !(b.modified || b.deleted || b.isCustom)) return false;
      if (q && !(b.text || "").toLowerCase().includes(q) && !(b.originalText || "").toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });

    els.blockList.innerHTML = "";
    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.style.cssText = "padding:16px 8px;text-align:center;color:#71717a;font-size:12px;";
      empty.textContent = state.filter === "edited" ? "Chưa có dòng chữ nào được sửa." : "Không tìm thấy văn bản.";
      els.blockList.appendChild(empty);
      return;
    }

    for (const blk of filtered) {
      const item = document.createElement("div");
      const isEdited = blk.modified || blk.deleted || blk.isCustom;
      item.className = `block-item${blk.id === state.selectedBlockId ? " selected" : ""}${blk.deleted ? " deleted" : ""}`;
      item.innerHTML = `
        <div class="block-item-text">${isEdited ? '<span class="dot-edited"></span>' : ""}${escapeHtml(blk.text || "(Đã xóa)")}</div>
        <div class="block-item-meta">
          <span>${escapeHtml(blk.fontFamily)} · ${blk.fontSize}px</span>
          <span>${blk.source === "pdf_native" ? "PDF gốc" : blk.source === "custom_region" ? "Khoanh vùng" : `OCR ${blk.confidence}%`}</span>
        </div>
      `;
      item.onclick = () => selectBlock(blk.id, true);
      els.blockList.appendChild(item);
    }
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  }

  function selectBlock(blockId, focusText = false) {
    state.selectedBlockId = blockId;
    renderBlockList();
    syncInspector();
    drawStage();
    if (focusText && blockId) {
      els.editText.focus();
      els.editText.select();
    }
  }

  // Right Inspector sync
  function syncInspector() {
    const blk = getSelectedBlock();
    if (!blk) {
      els.inspectorEmpty.classList.remove("hidden");
      els.inspectorContent.classList.add("hidden");
      return;
    }

    els.inspectorEmpty.classList.add("hidden");
    els.inspectorContent.classList.remove("hidden");

    const srcLabel =
      blk.source === "pdf_native"
        ? "Trích xuất chuẩn từ PDF gốc"
        : blk.source === "custom_region"
        ? "Khớp mẫu từ vùng khoanh"
        : `Quét OCR (${blk.confidence}%) + Khớp mẫu`;
    els.styleMatchMeta.textContent = srcLabel;
    els.detectedFontPill.textContent = blk.detectedFontName || blk.fontFamily;
    els.detectedFontPill.title = blk.detectedFontName || blk.fontFamily;

    els.editText.value = blk.text || "";
    els.editFontFamily.value = blk.fontFamily || "Liberation Sans";
    els.editFontSize.value = Math.round(blk.fontSize || 16);
    els.editColor.value = blk.color || "#111111";
    els.editColorHex.value = blk.color || "#111111";

    els.toggleBold.classList.toggle("active", Boolean(blk.bold));
    els.toggleItalic.classList.toggle("active", Boolean(blk.italic));
    els.toggleUnderline.classList.toggle("active", Boolean(blk.underline));

    document.querySelectorAll("[data-align]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.align === (blk.align || "left"));
    });

    els.editLetterSpacing.value = blk.letterSpacing || 0;
    els.valSpacing.textContent = String(blk.letterSpacing || 0);
    els.editLineHeight.value = blk.lineHeight || 1.2;
    els.valLineHeight.textContent = String(blk.lineHeight || 1.2);

    els.editBgMode.value = blk.bgMode || "inpaint";
    els.editBgColor.value = blk.bgColor || "#ffffff";
    els.editBgHex.value = blk.bgColor || "#ffffff";

    const opPct = Math.round((blk.opacity != null ? blk.opacity : 1) * 100);
    els.editOpacity.value = opPct;
    els.valOpacity.textContent = String(opPct);

    els.editOffsetX.value = Math.round(blk.offsetX || 0);
    els.editOffsetY.value = Math.round(blk.offsetY || 0);
    const rotVal = Number(blk.rotation || 0);
    els.editRotation.value = rotVal;
    els.valRotation.textContent = String(rotVal);

    els.btnDeleteBlock.textContent = blk.deleted ? "Khôi phục dòng chữ đã xóa" : "Xóa dòng chữ này khỏi tài liệu";
  }

  function mutateSelected(updater) {
    const blk = getSelectedBlock();
    if (!blk) return;
    updater(blk);
    blk.modified = true;
    state.serverPreviewImg = null; // Invalidate cached server preview on edit
    drawStage();
    renderBlockList();
  }

  // Canvas coordinate helper
  function getCanvasCoords(ev) {
    const rect = els.overlayCanvas.getBoundingClientRect();
    const x = (ev.clientX - rect.left) / state.zoom;
    const y = (ev.clientY - rect.top) / state.zoom;
    return { x, y };
  }

  function hitTestBlock(x, y) {
    const blocks = getPageBlocks();
    // Reverse order so top/custom blocks get priority
    for (let i = blocks.length - 1; i >= 0; i--) {
      const b = blocks[i];
      const bx = b.x + (Number(b.offsetX) || 0);
      const by = b.y + (Number(b.offsetY) || 0);
      const pad = 4;
      if (x >= bx - pad && x <= bx + b.w + pad && y >= by - pad && y <= by + b.h + pad) {
        return b;
      }
    }
    return null;
  }

  // Canvas Pointer Events
  els.overlayCanvas.addEventListener("mousedown", (ev) => {
    if (!state.doc || state.showOriginal) return;
    const pt = getCanvasCoords(ev);

    if (state.mode === "select") {
      const hit = hitTestBlock(pt.x, pt.y);
      if (hit) {
        selectBlock(hit.id, false);
        state.draggingBlock = true;
        state.dragStart = pt;
        state.dragInitialOffset = { x: Number(hit.offsetX) || 0, y: Number(hit.offsetY) || 0 };
      } else {
        selectBlock(null, false);
      }
    } else if (state.mode === "region") {
      state.drawingRegion = true;
      state.regionStart = pt;
      state.regionCurrent = pt;
      updateMarquee();
    } else if (state.mode === "add") {
      createNewTextAt(pt.x, pt.y);
    }
  });

  window.addEventListener("mousemove", (ev) => {
    if (!state.doc) return;
    const pt = getCanvasCoords(ev);

    if (state.draggingBlock && state.dragStart) {
      const blk = getSelectedBlock();
      if (!blk) return;
      const dx = Math.round(pt.x - state.dragStart.x);
      const dy = Math.round(pt.y - state.dragStart.y);
      if (Math.abs(dx) > 1 || Math.abs(dy) > 1) {
        blk.offsetX = state.dragInitialOffset.x + dx;
        blk.offsetY = state.dragInitialOffset.y + dy;
        blk.modified = true;
        state.serverPreviewImg = null;
        els.editOffsetX.value = blk.offsetX;
        els.editOffsetY.value = blk.offsetY;
        drawStage();
      }
      return;
    }

    if (state.drawingRegion && state.regionStart) {
      state.regionCurrent = pt;
      updateMarquee();
      return;
    }

    if (state.mode === "select" && ev.target === els.overlayCanvas) {
      const hit = hitTestBlock(pt.x, pt.y);
      const newHover = hit ? hit.id : null;
      if (newHover !== state.hoveredBlockId) {
        state.hoveredBlockId = newHover;
        els.overlayCanvas.style.cursor = hit ? "pointer" : "default";
        drawStage();
      }
    }
  });

  window.addEventListener("mouseup", async () => {
    if (state.draggingBlock) {
      state.draggingBlock = false;
      state.dragStart = null;
      renderBlockList();
    }
    if (state.drawingRegion && state.regionStart && state.regionCurrent) {
      state.drawingRegion = false;
      els.regionMarquee.classList.add("hidden");

      const x = Math.min(state.regionStart.x, state.regionCurrent.x);
      const y = Math.min(state.regionStart.y, state.regionCurrent.y);
      const w = Math.abs(state.regionCurrent.x - state.regionStart.x);
      const h = Math.abs(state.regionCurrent.y - state.regionStart.y);
      state.regionStart = null;
      state.regionCurrent = null;

      if (w >= 12 && h >= 10) {
        await analyzeCustomRegion(x, y, w, h);
      }
    }
  });

  els.overlayCanvas.addEventListener("dblclick", (ev) => {
    if (state.mode !== "select" || !state.doc) return;
    const pt = getCanvasCoords(ev);
    const hit = hitTestBlock(pt.x, pt.y);
    if (hit) {
      selectBlock(hit.id, true);
    }
  });

  function updateMarquee() {
    if (!state.regionStart || !state.regionCurrent) return;
    const x = Math.min(state.regionStart.x, state.regionCurrent.x) * state.zoom;
    const y = Math.min(state.regionStart.y, state.regionCurrent.y) * state.zoom;
    const w = Math.abs(state.regionCurrent.x - state.regionStart.x) * state.zoom;
    const h = Math.abs(state.regionCurrent.y - state.regionStart.y) * state.zoom;

    els.regionMarquee.style.left = `${x}px`;
    els.regionMarquee.style.top = `${y}px`;
    els.regionMarquee.style.width = `${w}px`;
    els.regionMarquee.style.height = `${h}px`;
    els.regionMarquee.classList.remove("hidden");
  }

  async function readErrorDetail(res, fallbackMsg) {
    try {
      const data = await res.json();
      if (data && data.detail) return String(data.detail);
    } catch (_) {
      try {
        const txt = (await res.text()).trim();
        if (txt) return `${fallbackMsg} (HTTP ${res.status}): ${txt.slice(0, 140)}`;
      } catch (_) {}
    }
    return `${fallbackMsg} (HTTP ${res.status})`;
  }

  async function analyzeCustomRegion(x, y, w, h) {
    setLoading(true, "Đang quét vùng đã chọn & khớp mẫu chữ...");
    try {
      const res = await fetch(`/api/documents/${state.doc.docId}/analyze-region`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          page: state.currentPage,
          x,
          y,
          w,
          h,
          lang: els.ocrLang.value,
        }),
      });
      if (!res.ok) throw new Error(await readErrorDetail(res, "Không thể phân tích vùng đã chọn"));
      const data = await res.json();
      state.doc.blocks.push(data.block);
      setToolMode("select");
      selectBlock(data.block.id, true);
      showToast("Đã nhận diện mẫu chữ cho vùng vừa khoanh.");
    } catch (err) {
      showToast(err.message, { isError: true, duration: 7000 });
    } finally {
      setLoading(false);
    }
  }

  function createNewTextAt(x, y) {
    const newBlk = {
      id: `custom_${Date.now()}`,
      page: state.currentPage,
      x: Math.round(x),
      y: Math.round(y),
      w: 220,
      h: 32,
      originalText: "",
      text: "Văn bản mới",
      fontFamily: "Liberation Sans",
      detectedFontName: "Thêm mới",
      fontSize: 22,
      color: "#18181b",
      bgColor: "#ffffff",
      bgMode: "transparent",
      bold: false,
      italic: false,
      underline: false,
      align: "left",
      letterSpacing: 0,
      lineHeight: 1.2,
      opacity: 1,
      offsetX: 0,
      offsetY: 0,
      rotation: 0,
      source: "custom_region",
      confidence: 100,
      modified: true,
      deleted: false,
      isCustom: true,
      eraseOriginal: false,
    };
    state.doc.blocks.push(newBlk);
    setToolMode("select");
    selectBlock(newBlk.id, true);
  }

  function setToolMode(mode) {
    state.mode = mode;
    document.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.mode === mode);
    });
    els.canvasStack.classList.toggle("mode-region", mode === "region");
    els.canvasStack.classList.toggle("mode-add", mode === "add");

    if (mode === "select") {
      els.stageHint.textContent = "Nhấp vào bất kỳ dòng chữ nào để chỉnh sửa • Kéo khối đã chọn để di chuyển vị trí";
    } else if (mode === "region") {
      els.stageHint.textContent = "Kéo chuột khoanh một hình chữ nhật quanh chữ cần sửa để tự động nhận diện mẫu chữ";
    } else {
      els.stageHint.textContent = "Nhấp vào vị trí bất kỳ trên trang để thêm văn bản mới";
    }
  }

  // Server-side Inpaint Preview
  async function renderServerPreview() {
    if (!state.doc) return;
    setLoading(true, "Đang kết xuất xem trước với xóa nền Inpaint...");
    try {
      const res = await fetch(`/api/documents/${state.doc.docId}/preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          format: "png",
          page: state.currentPage,
          blocks: state.doc.blocks,
        }),
      });
      if (!res.ok) throw new Error(await readErrorDetail(res, "Lỗi kết xuất xem trước"));
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const img = new Image();
      img.onload = () => {
        state.serverPreviewImg = img;
        drawStage();
        URL.revokeObjectURL(url);
        showToast("Đã cập nhật bản xem trước Inpaint thực tế.");
      };
      img.src = url;
    } catch (err) {
      showToast(err.message, { isError: true, duration: 7000 });
    } finally {
      setLoading(false);
    }
  }

  // Export PNG / PDF via 2-step prepare + direct GET download URL
  async function exportDocument(format) {
    if (!state.doc) return;
    setLoading(true, format === "pdf" ? "Đang xuất file PDF..." : "Đang xuất ảnh PNG sắc nét...");
    try {
      const res = await fetch(`/api/documents/${state.doc.docId}/prepare-export`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          format,
          page: state.currentPage,
          blocks: state.doc.blocks,
        }),
      });
      if (!res.ok) throw new Error(await readErrorDetail(res, "Xuất tài liệu thất bại"));
      const data = await res.json();
      const downloadUrl = data.downloadUrl;
      const filename = data.filename || (format === "pdf" ? "document_edited.pdf" : "document_edited.png");
      const sizeKb = Math.max(1, Math.round((Number(data.sizeBytes) || 0) / 1024));

      const a = document.createElement("a");
      a.href = downloadUrl;
      a.download = filename;
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      a.remove();

      showToast(`Đã xuất ${filename} (${sizeKb} KB)`, {
        duration: 12000,
        actionLabel: "Tải lại file",
        actionHref: downloadUrl,
        actionDownload: filename,
      });
    } catch (err) {
      showToast(err.message || "Xuất tài liệu thất bại", { isError: true, duration: 7000 });
    } finally {
      setLoading(false);
    }
  }

  // Rescan current page with OCR
  async function rescanCurrentPage() {
    if (!state.doc) return;
    setLoading(true, `Đang quét lại trang ${state.currentPage + 1} bằng Tesseract OCR...`);
    try {
      const res = await fetch(`/api/documents/${state.doc.docId}/rescan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ page: state.currentPage, lang: els.ocrLang.value }),
      });
      if (!res.ok) throw new Error(await readErrorDetail(res, "Quét lại OCR thất bại"));
      const data = await res.json();
      state.doc.blocks = state.doc.blocks
        .filter((b) => b.page !== state.currentPage)
        .concat(data.blocks);
      state.selectedBlockId = null;
      state.serverPreviewImg = null;
      renderBlockList();
      syncInspector();
      drawStage();
      showToast(`Đã quét OCR mới: tìm thấy ${data.blocks.length} khối chữ.`);
    } catch (err) {
      showToast(err.message, { isError: true, duration: 7000 });
    } finally {
      setLoading(false);
    }
  }

  // Rotate or Auto-Deskew current page
  async function rotateCurrentPage({ auto = false, angle = 0 }) {
    if (!state.doc) return;
    setLoading(
      true,
      auto
        ? "Đang đo góc nghiêng, căn thẳng trang & quét lại OCR..."
        : `Đang xoay trang ${angle}° & quét lại OCR...`
    );
    try {
      const res = await fetch(`/api/documents/${state.doc.docId}/rotate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          page: state.currentPage,
          auto,
          angle,
          lang: els.ocrLang.value,
        }),
      });
      if (!res.ok) throw new Error(await readErrorDetail(res, "Không thể xoay trang"));
      const data = await res.json();

      const pMeta = getPageMeta();
      if (pMeta) {
        pMeta.width = data.width;
        pMeta.height = data.height;
      }
      state.doc.blocks = state.doc.blocks
        .filter((b) => b.page !== state.currentPage)
        .concat(data.blocks);
      state.selectedBlockId = null;
      state.serverPreviewImg = null;
      els.pageAngleSlider.value = 0;
      els.pageAngleVal.textContent = "0°";

      loadCurrentPage(true);
      if (auto) {
        showToast(
          Math.abs(data.appliedAngle) < 0.05
            ? "Trang đã thẳng sẵn (góc nghiêng < 0.3°)."
            : `Đã tự động căn thẳng (${data.appliedAngle > 0 ? "+" : ""}${data.appliedAngle}°) và quét lại ${data.blocks.length} khối chữ.`
        );
      } else {
        showToast(`Đã xoay trang ${data.appliedAngle}° và quét lại ${data.blocks.length} khối chữ.`);
      }
    } catch (err) {
      showToast(err.message, { isError: true, duration: 7000 });
    } finally {
      setLoading(false);
    }
  }

  // Event Wiring
  els.fileInput.addEventListener("change", (ev) => {
    const file = ev.target.files && ev.target.files[0];
    if (file) uploadFile(file);
    ev.target.value = "";
  });

  ["dragenter", "dragover"].forEach((evt) => {
    els.dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      els.dropzone.classList.add("drag-over");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    els.dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      els.dropzone.classList.remove("drag-over");
    });
  });
  els.dropzone.addEventListener("drop", (e) => {
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) uploadFile(file);
  });

  els.btnSamplePdf.addEventListener("click", () => loadSample("pdf"));
  els.btnSampleImg.addEventListener("click", () => loadSample("image"));

  els.brandHome.addEventListener("click", () => {
    if (!state.doc) return;
    els.workspaceView.classList.add("hidden");
    els.editorTools.classList.add("hidden");
    els.exportActions.classList.add("hidden");
    els.docFilename.classList.add("hidden");
    els.welcomeView.classList.remove("hidden");
  });

  document.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setToolMode(btn.dataset.mode));
  });

  els.btnCompare.addEventListener("click", () => {
    state.showOriginal = !state.showOriginal;
    els.btnCompare.classList.toggle("active-toggle", state.showOriginal);
    drawStage();
  });

  els.btnBoxes.addEventListener("click", () => {
    state.showBoxes = !state.showBoxes;
    els.btnBoxes.classList.toggle("active-toggle", state.showBoxes);
    drawStage();
  });

  els.zoomOut.addEventListener("click", () => setZoom(state.zoom - 0.12));
  els.zoomIn.addEventListener("click", () => setZoom(state.zoom + 0.12));
  els.zoomFit.addEventListener("click", fitToStage);

  els.btnExportPng.addEventListener("click", () => exportDocument("png"));
  els.btnExportPdf.addEventListener("click", () => exportDocument("pdf"));
  els.btnRescanOcr.addEventListener("click", rescanCurrentPage);
  els.btnAutoDeskew.addEventListener("click", () => rotateCurrentPage({ auto: true }));
  els.btnRotCcw.addEventListener("click", () => rotateCurrentPage({ angle: -90 }));
  els.btnRotCw.addEventListener("click", () => rotateCurrentPage({ angle: 90 }));
  els.pageAngleSlider.addEventListener("input", (e) => {
    els.pageAngleVal.textContent = `${e.target.value}°`;
  });
  els.btnApplyAngle.addEventListener("click", () => {
    const ang = Number(els.pageAngleSlider.value) || 0;
    if (Math.abs(ang) >= 0.1) rotateCurrentPage({ angle: ang });
  });
  els.btnRenderPreview.addEventListener("click", renderServerPreview);

  els.blockSearch.addEventListener("input", (e) => {
    state.searchQuery = e.target.value;
    renderBlockList();
  });

  document.querySelectorAll(".filter-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.filter = tab.dataset.filter;
      document.querySelectorAll(".filter-tab").forEach((t) => t.classList.toggle("active", t === tab));
      renderBlockList();
    });
  });

  // Inspector input bindings
  els.editText.addEventListener("input", (e) => {
    mutateSelected((b) => {
      b.text = e.target.value;
      b.deleted = false;
    });
  });

  els.editFontFamily.addEventListener("change", (e) => {
    mutateSelected((b) => {
      b.fontFamily = e.target.value;
    });
  });

  els.editFontSize.addEventListener("input", (e) => {
    const val = Math.max(6, Math.min(200, Number(e.target.value) || 16));
    mutateSelected((b) => {
      b.fontSize = val;
    });
  });

  els.sizeDec.addEventListener("click", () => {
    const cur = Number(els.editFontSize.value) || 16;
    const next = Math.max(6, cur - 1);
    els.editFontSize.value = next;
    mutateSelected((b) => {
      b.fontSize = next;
    });
  });

  els.sizeInc.addEventListener("click", () => {
    const cur = Number(els.editFontSize.value) || 16;
    const next = Math.min(200, cur + 1);
    els.editFontSize.value = next;
    mutateSelected((b) => {
      b.fontSize = next;
    });
  });

  els.editColor.addEventListener("input", (e) => {
    els.editColorHex.value = e.target.value;
    mutateSelected((b) => {
      b.color = e.target.value;
    });
  });

  els.editColorHex.addEventListener("change", (e) => {
    const v = e.target.value.trim();
    if (/^#[0-9a-fA-F]{6}$/.test(v)) {
      els.editColor.value = v;
      mutateSelected((b) => {
        b.color = v;
      });
    }
  });

  els.toggleBold.addEventListener("click", () => {
    mutateSelected((b) => {
      b.bold = !b.bold;
    });
    syncInspector();
  });

  els.toggleItalic.addEventListener("click", () => {
    mutateSelected((b) => {
      b.italic = !b.italic;
    });
    syncInspector();
  });

  els.toggleUnderline.addEventListener("click", () => {
    mutateSelected((b) => {
      b.underline = !b.underline;
    });
    syncInspector();
  });

  document.querySelectorAll("[data-align]").forEach((btn) => {
    btn.addEventListener("click", () => {
      mutateSelected((b) => {
        b.align = btn.dataset.align;
      });
      syncInspector();
    });
  });

  els.editLetterSpacing.addEventListener("input", (e) => {
    const v = Number(e.target.value);
    els.valSpacing.textContent = String(v);
    mutateSelected((b) => {
      b.letterSpacing = v;
    });
  });

  els.editLineHeight.addEventListener("input", (e) => {
    const v = Number(e.target.value);
    els.valLineHeight.textContent = String(v);
    mutateSelected((b) => {
      b.lineHeight = v;
    });
  });

  els.editBgMode.addEventListener("change", (e) => {
    mutateSelected((b) => {
      b.bgMode = e.target.value;
    });
  });

  els.editBgColor.addEventListener("input", (e) => {
    els.editBgHex.value = e.target.value;
    mutateSelected((b) => {
      b.bgColor = e.target.value;
    });
  });

  els.editBgHex.addEventListener("change", (e) => {
    const v = e.target.value.trim();
    if (/^#[0-9a-fA-F]{6}$/.test(v)) {
      els.editBgColor.value = v;
      mutateSelected((b) => {
        b.bgColor = v;
      });
    }
  });

  els.editOpacity.addEventListener("input", (e) => {
    const pct = Number(e.target.value);
    els.valOpacity.textContent = String(pct);
    mutateSelected((b) => {
      b.opacity = pct / 100;
    });
  });

  els.editOffsetX.addEventListener("input", (e) => {
    mutateSelected((b) => {
      b.offsetX = Number(e.target.value) || 0;
    });
  });

  els.editOffsetY.addEventListener("input", (e) => {
    mutateSelected((b) => {
      b.offsetY = Number(e.target.value) || 0;
    });
  });

  els.editRotation.addEventListener("input", (e) => {
    const v = Number(e.target.value) || 0;
    els.valRotation.textContent = String(v);
    mutateSelected((b) => {
      b.rotation = v;
    });
  });

  els.btnRevertBlock.addEventListener("click", () => {
    const blk = getSelectedBlock();
    if (!blk) return;
    blk.text = blk.originalText;
    blk.offsetX = 0;
    blk.offsetY = 0;
    blk.rotation = 0;
    blk.modified = false;
    blk.deleted = false;
    state.serverPreviewImg = null;
    syncInspector();
    renderBlockList();
    drawStage();
    showToast("Đã khôi phục nội dung gốc.");
  });

  els.btnDeleteBlock.addEventListener("click", () => {
    const blk = getSelectedBlock();
    if (!blk) return;
    if (blk.isCustom && !blk.originalText) {
      state.doc.blocks = state.doc.blocks.filter((b) => b.id !== blk.id);
      state.selectedBlockId = null;
    } else {
      blk.deleted = !blk.deleted;
      blk.modified = true;
    }
    state.serverPreviewImg = null;
    syncInspector();
    renderBlockList();
    drawStage();
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.selectedBlockId) {
      selectBlock(null, false);
    }
  });

  // Initialize
  loadFonts();
})();
