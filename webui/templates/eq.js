(() => {
  const presets = {
    "平直": [0, 0, 0, 0, 0, 0, 0],
    "低音": [4, 2.5, -1, 0, 0, 0.5, 0],
    "人声": [-2, -1, 0, 1.5, 2.5, 1, 0],
    "温暖": [1, 2, 1.5, 0, -0.5, -1.5, -1],
    "明亮": [-1, -0.5, 0, 0, 1, 2, 2.5]
  };
  const dialog = $("eqDialog");
  let gains = [...presets["平直"]], favorite = null;
  let sending = false, pending = null, timer = null;
  const payload = () => ({ enabled: $("eqOn").checked, gains: [...gains] });
  const same = (a, b) => b && a.every((v, i) => v === b[i]);
  const name = () => Object.keys(presets).find(k => same(gains, presets[k])) ||
    (same(gains, favorite) ? "我的预设" : "自定义");
  function status(message, error = false) {
    $("eqStatus").textContent = message;
    $("eqStatus").parentNode.classList.toggle("error", error);
    $("eqRetry").hidden = !error;
  }
  function render() {
    const enabled = $("eqOn").checked;
    $("eqName").textContent = enabled ? name() : "原声 · 均衡器已关闭";
    $("eqGraph").style.color = enabled ? "var(--blue)" : "var(--tertiary)";
    $("eqRecall").disabled = !favorite;
    for (const button of $("eqPresets").children)
      button.setAttribute("aria-pressed", String(enabled && name() === button.textContent));
    const points = gains.map((db, i) => {
      const input = $("eqGain" + i);
      input.value = db;
      input.style.setProperty("--lo", Math.min(50, 50 + db * 100 / 24) + "%");
      input.style.setProperty("--hi", Math.max(50, 50 + db * 100 / 24) + "%");
      const output = $("eqDb" + i);
      output.textContent = (db > 0 ? "+" : "") + db + " dB";
      output.classList.toggle("changed", db !== 0);
      input.setAttribute("aria-valuetext", output.textContent);
      return [6 + i * 48, 36 - db * 2.5];
    });
    const path = "M" + points.join(" L");
    $("eqLine").setAttribute("d", path);
    $("eqArea").setAttribute("d", path + " V72 H6 Z");
    $("eqDots").innerHTML = points.map(([x, y]) => '<circle cx="' + x + '" cy="' + y + '" r="3"/>').join("");
  }
  // Only one write in flight. During a drag, keep the most recent snapshot.
  async function send() {
    timer = null;
    if (sending || !pending) return;
    sending = true;
    const body = pending;
    pending = null;
    try {
      await api("/api/live-eq", { method: "POST", body: JSON.stringify(body) });
      if (!pending) {
        $("eqSummary").textContent = body.enabled ? name() : "原声";
        status(body.enabled ? "已保存 · 提升频段时自动降低总增益，减少削波。" : "已保存 · 拖动滑块或选择预设即可开启。");
      }
    } catch (_) {
      if (!pending) status("调音未保存，请检查网络连接。", true);
    } finally {
      sending = false;
      if (pending && !timer) timer = setTimeout(send, 60);
    }
  }
  function change(enable = true) {
    if (enable) $("eqOn").checked = true;
    render();
    pending = payload();
    status("正在保存…");
    if (!timer && !sending) timer = setTimeout(send, 70);
  }
  function select(values) {
    gains = [...values];
    change();
  }
  for (const [label, values] of Object.entries(presets)) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.onclick = () => select(values);
    $("eqPresets").append(button);
  }
  function makeBands() {
    if ($("eqBands").children.length) return;
    currentState.equalizer_bands.forEach((band, i) => {
      const row = document.createElement("label");
      row.className = "eq-band";
      row.innerHTML = '<span></span><input type="range" min="-12" max="12" step="0.5"><output></output>';
      row.firstChild.textContent = band.label;
      const input = row.querySelector("input");
      input.id = "eqGain" + i;
      input.setAttribute("aria-label", band.label);
      row.lastChild.id = "eqDb" + i;
      row.lastChild.setAttribute("for", input.id);
      input.oninput = () => { gains[i] = Number(input.value); change(); };
      $("eqBands").append(row);
    });
  }
  $("eqOpen").onclick = async () => {
    if (!currentState?.equalizer_bands) return;
    makeBands();
    dialog.showModal();
    if (pending || sending || !$("eqRetry").hidden) return;
    $("eqControls").disabled = true;
    $("eqSupport").hidden = false;
    $("eqSupport").textContent = "正在检查接收端…";
    status("");
    try {
      const data = await api("/api/live-eq");
      favorite = data.favorite;
      gains = data.gains;
      $("eqOn").checked = data.enabled;
      render();
      $("eqSupport").hidden = data.supported === true;
      $("eqSupport").textContent = data.supported === false
        ? "当前接收端不支持实时调音，请同步更新接收端镜像。"
        : "未能确认接收端版本。请确保两个镜像均支持实时调音。";
      $("eqControls").disabled = data.supported === false;
      if (!$("eqControls").disabled) status("边听边调，自动保存。关闭开关可对比原声。");
    } catch (_) {
      $("eqSupport").textContent = "读取失败，请关闭窗口后重试。";
    }
  };
  $("eqOn").onchange = () => change(false);
  $("eqRetry").onclick = () => change(false);
  $("eqRecall").onclick = () => select(favorite);
  $("eqStore").onclick = async () => {
    const body = payload();
    $("eqStore").disabled = true;
    try {
      await api("/api/live-eq/favorite", { method: "POST", body: JSON.stringify(body) });
      favorite = body.gains;
      render();
      $("eqStore").textContent = "已保存";
    } catch (_) {
      $("eqStore").textContent = "保存失败，点击重试";
    } finally {
      $("eqStore").disabled = false;
      setTimeout(() => { $("eqStore").textContent = "保存为我的预设"; }, 2200);
    }
  };
  $("eqClose").onclick = () => dialog.close();
  dialog.onclick = event => { if (event.target === dialog) dialog.close(); };
  dialog.onclose = () => {
    clearTimeout(timer);
    send();
  };
})();
