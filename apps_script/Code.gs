/**
 * Google Apps Script bound to the screening sheet (Extensions → Apps Script).
 * Copy of the deployed script, kept here for version history — edits must be pasted into the sheet's editor.
 *
 * Buttons: "Run screen" → runScreener, "Refine Prompts" → refinePrompts.
 * Script Properties (Project Settings → Script Properties), never in code:
 *   WEBHOOK_URL    — https://<railway-app>/run
 *   WEBHOOK_SECRET — same value as WEBHOOK_SECRET on Railway
 */

function runScreener() {
  callServer_("/run", "Screener");
}

function refinePrompts() {
  callServer_("/refine", "Refine Prompts");
}

// Shared helper (the trailing _ hides it from the Run menu / button picker)
function callServer_(path, title) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var props = PropertiesService.getScriptProperties();
  var baseUrl = props.getProperty("WEBHOOK_URL");
  var secret = props.getProperty("WEBHOOK_SECRET");

  if (!baseUrl || !secret) {
    ss.toast("WEBHOOK_URL or WEBHOOK_SECRET is missing in Script Properties.", title, 10);
    return;
  }

  // WEBHOOK_URL ends with /run; swap only that ending, nothing else in the URL
  var url = baseUrl.replace(/\/run\/?$/, "") + path;

  try {
    var response = UrlFetchApp.fetch(url, {
      method: "post",
      headers: { "X-Webhook-Secret": secret },
      muteHttpExceptions: true,
    });
    var message = response.getContentText();
    try {
      var body = JSON.parse(message);
      message = body.status || body.error || message;  // show the readable part only
    } catch (ignored) {}
    ss.toast(message, title, 8);
  } catch (e) {
    ss.toast("Error: " + e.message, title, 8);
  }
}
