"""Activation and hardware-lockout page shown until MAVIS holds a valid perpetual license."""
import html

HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MAVIS · One-Time Hardware Activation</title>
<style>
  :root{--brand:#00a9b4;--accent:#c90823;--ink:#183536;--muted:#52696a;--bg:#f5f7f7;--card:#ffffff;--border:#d4dddd}
  *{box-sizing:border-box}
  body{background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,sans-serif;margin:0;padding:32px 16px}
  main{max-width:680px;margin:0 auto;background:var(--card);border:1px solid var(--border);border-radius:10px;padding:28px 32px;box-shadow:0 8px 24px rgba(24,53,54,.06)}
  h1{margin:0 0 6px;color:var(--ink);font-size:1.55rem}
  .sub{margin:0 0 20px;color:var(--muted);font-size:.95rem}
  .banner{padding:12px 14px;border-radius:6px;margin:0 0 18px;font-size:.95rem;border:1px solid #d7e7e8;background:#eef7f8}
  .banner.lockout{background:#fdf0f1;border-color:#ebb8be;color:#7a0c1b}
  label{display:block;font-weight:600;margin:16px 0 6px}
  .code-row{display:flex;gap:8px;align-items:stretch}
  code#device{flex:1;display:block;padding:12px 14px;background:#f8fbfb;border:1px solid var(--border);border-radius:6px;font:13px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;overflow-wrap:anywhere}
  textarea,input{width:100%;padding:10px 12px;border:1px solid var(--border);border-radius:6px;font:14px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;color:var(--ink)}
  textarea{height:132px;resize:vertical}
  .actions{display:flex;gap:10px;align-items:center;margin-top:14px;flex-wrap:wrap}
  button{background:var(--brand);color:#fff;border:0;border-radius:6px;padding:11px 18px;font:600 15px system-ui,sans-serif;cursor:pointer}
  button.secondary{background:#e7efef;color:var(--ink)}
  button:disabled{opacity:.55;cursor:default}
  #message,#appeal-message{margin:12px 0 0;font-size:.94rem;min-height:1.4em}
  .err{color:var(--accent)}
  .ok{color:#0d6e52}
  details{margin-top:24px;border-top:1px solid var(--border);padding-top:16px}
  summary{cursor:pointer;font-weight:600;color:var(--muted)}
  pre#appeal-ticket{background:#f8fbfb;border:1px solid var(--border);border-radius:6px;padding:12px;font:12px/1.4 ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere}
</style>
</head>
<body>
<main>
  <h1>MAVIS · Activate this computer</h1>
  <p class="sub">One-time perpetual single-machine license · Hardware-locked · No subscription</p>
  <div class="banner __BANNER_CLASS__" role="status">__STATUS_NOTICE__</div>
  <label for="device">Hardware Device Code</label>
  <div class="code-row">
    <code id="device">__DEVICE__</code>
    <button type="button" class="secondary" id="copy-device">Copy</button>
  </div>
  <label for="license">Gumroad license key, MAV1… key, or signed activation JSON</label>
  <textarea id="license" spellcheck="false" autocomplete="off" placeholder="Paste your Gumroad key (XXXXXXXX-XXXXXXXX-XXXXXXXX-XXXXXXXX), MAV1... key, or signed JSON"></textarea>
  <div class="actions">
    <button type="button" id="activate">Activate MAVIS</button>
  </div>
  <p id="message" role="status"></p>
  <details>
    <summary>Moved MAVIS to a new PC or replaced hardware? Request a transfer</summary>
    <p class="sub" style="margin-top:8px">Enter your purchase email and a brief note to generate a hardware transfer request for Tomey General Company support.</p>
    <label for="appeal-email">Contact email</label>
    <input id="appeal-email" type="email" autocomplete="email" placeholder="you@example.com">
    <label for="appeal-note">Reason (optional)</label>
    <input id="appeal-note" type="text" maxlength="400" placeholder="e.g. Replaced motherboard / moved to new workstation">
    <div class="actions">
      <button type="button" class="secondary" id="send-appeal">Prepare transfer request</button>
    </div>
    <p id="appeal-message" role="status"></p>
    <pre id="appeal-ticket" hidden></pre>
  </details>
</main>
<script>
const token='__STUDIO_TOKEN__';
document.getElementById('copy-device').addEventListener('click',async()=>{
  const text=document.getElementById('device').textContent.trim();
  try{await navigator.clipboard.writeText(text);document.getElementById('copy-device').textContent='Copied';}
  catch(_){window.getSelection().selectAllChildren(document.getElementById('device'));}
});
document.getElementById('activate').addEventListener('click',async()=>{
  const message=document.getElementById('message');
  message.className='';
  message.textContent='Verifying signature and hardware lock…';
  try{
    const response=await fetch('/activation',{
      method:'POST',
      headers:{'X-Studio-Token':token,'Content-Type':'application/json'},
      body:JSON.stringify({license:document.getElementById('license').value})
    });
    const data=await response.json();
    if(!response.ok)throw Error(data.error||'Activation failed');
    message.className='ok';
    message.textContent='Activated. Loading MAVIS…';
    location.reload();
  }catch(error){
    message.className='err';
    message.textContent=error.message;
  }
});
document.getElementById('send-appeal').addEventListener('click',async()=>{
  const msg=document.getElementById('appeal-message');
  const box=document.getElementById('appeal-ticket');
  msg.className='';
  msg.textContent='Preparing request…';
  box.hidden=true;
  try{
    const response=await fetch('/activation/appeal',{
      method:'POST',
      headers:{'X-Studio-Token':token,'Content-Type':'application/json'},
      body:JSON.stringify({
        email:document.getElementById('appeal-email').value,
        note:document.getElementById('appeal-note').value
      })
    });
    const data=await response.json();
    if(!response.ok)throw Error(data.error||'Request failed');
    msg.className='ok';
    msg.textContent=data.submitted
      ?'Transfer request submitted to Tomey General Company support.'
      :'Copy the request block below and email it to Tomey General Company support.';
    box.textContent=JSON.stringify(data.ticket,null,2);
    box.hidden=false;
  }catch(error){
    msg.className='err';
    msg.textContent=error.message;
  }
});
</script>
</body>
</html>
"""


def render_activation_page(device, studio_token, status=None):
    """Render the activation / hardware-lockout HTML with strict HTML escaping."""
    code = (status or {}).get("code", "missing")
    reason = (status or {}).get("reason") or (
        "Send the Hardware Device Code below when purchasing or requesting your one-time license, "
        "then paste the signed key to unlock MAVIS permanently on this machine."
    )
    banner_class = "lockout" if code in {"hardware_mismatch", "invalid", "tampered"} else ""
    if code == "hardware_mismatch":
        notice = "Hardware Lockout: " + reason + " Copying MAVIS to another machine requires a license issued for this computer."
    elif code == "missing":
        notice = (
            "This computer is not yet activated. Copy your Hardware Device Code below to receive "
            "your one-time perpetual MAVIS license key."
        )
    else:
        notice = reason
    return (
        HTML.replace("__DEVICE__", html.escape(str(device), quote=True))
        .replace("__STUDIO_TOKEN__", html.escape(str(studio_token), quote=True))
        .replace("__BANNER_CLASS__", banner_class)
        .replace("__STATUS_NOTICE__", html.escape(notice, quote=True))
    )
