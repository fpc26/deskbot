"use strict";

const assert = require("assert");
const copy = require("../app/deskbot/static/copy.js");

function fakeDocument(execResult) {
  const calls = [];
  const area = {
    value: "",
    style: {},
    parentNode: null,
    attrs: {},
    setAttribute(name, value) {
      this.attrs[name] = value;
      calls.push(["setAttribute", name, value]);
    },
    focus() {
      calls.push(["focus"]);
    },
    select() {
      calls.push(["select"]);
    },
    setSelectionRange(start, end) {
      calls.push(["setSelectionRange", start, end]);
    },
  };
  const doc = {
    body: {
      appendChild(node) {
        node.parentNode = this;
        calls.push(["append"]);
      },
      removeChild(node) {
        node.parentNode = null;
        calls.push(["remove"]);
      },
    },
    createElement(tag) {
      calls.push(["createElement", tag]);
      return area;
    },
    execCommand(command) {
      calls.push(["execCommand", command, area.value, area.attrs.readonly]);
      if (execResult === "throw") {
        throw new Error("copy blocked");
      }
      return execResult;
    },
  };
  return { doc, area, calls };
}

async function main() {
  const insecure = fakeDocument(true);
  let clipboardCalls = 0;
  const insecureResult = await copy.copyText("deskbot-message", {
    isSecureContext: false,
    navigator: {
      clipboard: {
        writeText: async () => {
          clipboardCalls += 1;
        },
      },
    },
    document: insecure.doc,
  });
  assert.strictEqual(insecureResult, "copied");
  assert.strictEqual(clipboardCalls, 0);
  assert.deepStrictEqual(
    insecure.calls.filter((call) => call[0] !== "focus" && call[0] !== "append" && call[0] !== "remove"),
    [
      ["createElement", "textarea"],
      ["setAttribute", "readonly", ""],
      ["setAttribute", "aria-hidden", "true"],
      ["select"],
      ["setSelectionRange", 0, "deskbot-message".length],
      ["execCommand", "copy", "deskbot-message", ""],
    ],
  );

  const blocked = fakeDocument(false);
  const manual = await copy.copyText("secret-key", {
    isSecureContext: false,
    navigator: {},
    document: blocked.doc,
  });
  assert.strictEqual(manual, "manual");

  const secure = fakeDocument(false);
  let written = "";
  const secureResult = await copy.copyText("secure-copy", {
    isSecureContext: true,
    navigator: {
      clipboard: {
        writeText: async (text) => {
          written = text;
        },
      },
    },
    document: secure.doc,
  });
  assert.strictEqual(secureResult, "copied");
  assert.strictEqual(written, "secure-copy");
  assert.strictEqual(secure.calls.length, 0);

  const rejected = fakeDocument(true);
  const fallback = await copy.copyText("after-reject", {
    isSecureContext: true,
    navigator: {
      clipboard: {
        writeText: async () => {
          throw new Error("denied");
        },
      },
    },
    document: rejected.doc,
  });
  assert.strictEqual(fallback, "copied");
  assert.ok(rejected.calls.some((call) => call[0] === "execCommand"));

  console.log("copy fallback tests passed");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
