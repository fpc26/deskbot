(function (root) {
  function copyWithExecCommand(text, doc) {
    if (!doc || !doc.body || typeof doc.createElement !== "function") {
      return false;
    }
    const area = doc.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.setAttribute("aria-hidden", "true");
    area.style.position = "fixed";
    area.style.top = "0";
    area.style.left = "0";
    area.style.width = "1px";
    area.style.height = "1px";
    area.style.padding = "0";
    area.style.border = "0";
    area.style.opacity = "0";
    doc.body.appendChild(area);
    area.focus();
    area.select();
    area.setSelectionRange(0, text.length);
    let copied = false;
    try {
      copied = doc.execCommand("copy") === true;
    } catch (_err) {
      copied = false;
    }
    if (area.parentNode) {
      area.parentNode.removeChild(area);
    }
    return copied;
  }

  async function copyText(text, env) {
    const win = env || root;
    const doc = win.document;
    const clipboard = win.navigator && win.navigator.clipboard;
    if (win.isSecureContext && clipboard && typeof clipboard.writeText === "function") {
      try {
        await clipboard.writeText(text);
        return "copied";
      } catch (_err) {
        // Plain HTTP is not a secure context. Fall through when the API rejects.
      }
    }
    if (copyWithExecCommand(text, doc)) {
      return "copied";
    }
    return "manual";
  }

  root.DeskbotCopy = { copyText, copyWithExecCommand };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = root.DeskbotCopy;
  }
})(typeof window !== "undefined" ? window : globalThis);
