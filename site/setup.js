(() => {
  'use strict';
  const root = document.querySelector('#setup-wizard');
  if (!root) return;
  const key = 'ootxmm-setup-v1';
  const state = {role: 'join', emulator: 'bizhawk', hosting: 'web', wiikey: 'key', checked: {}};
  const choices = {role: ['join', 'host', 'solo'], emulator: ['bizhawk', 'pj64', 'dolphin'], hosting: ['web', 'local'], wiikey: ['key', 'nokey']};
  let storage = true;
  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (saved && typeof saved === 'object') {
      for (const name of Object.keys(choices)) {
        if (choices[name].includes(saved[name])) state[name] = saved[name];
      }
      if (saved.checked && typeof saved.checked === 'object') {
        for (const [id, value] of Object.entries(saved.checked)) if (value === true) state.checked[id] = true;
      }
    }
  } catch { storage = false; }
  function save() {
    try { localStorage.setItem(key, JSON.stringify(state)); } catch { storage = false; }
    const note = document.querySelector('#setup-storage');
    note.textContent = 'Checkmarks cannot be saved in this browser.';
    note.hidden = storage;
  }
  const detail = (anchor, label = 'Details') => `<a href="#${anchor}" data-reference>${label}</a>`;
  const steps = {
    install: ['Install Archipelago', 'Install <a href="https://github.com/ArchipelagoMW/Archipelago/releases/tag/0.6.8">Archipelago 0.6.8</a>. Have your own Ocarina of Time 1.0 NTSC-U and Majora’s Mask NTSC-U ROMs.'],
    bizhawk: ['Install BizHawk', 'Install <a href="https://github.com/TASEmulators/BizHawk/releases/tag/2.11.1">BizHawk 2.11.1</a>.'],
    pj64: ['Install Luna’s Project64', 'Install <a href="https://github.com/Luna-Project64/Luna-Project64/releases">Luna’s Project64</a> (Windows). It uses the same <code>.z64</code> ROM as BizHawk.'],
    dolphin: ['Install Dolphin', '<strong>Experimental:</strong> Dolphin is less tested than BizHawk. Use BizHawk for a run you want to finish. Install <a href="https://dolphin-emu.org/download/">Dolphin</a>. Keep your own Majora’s Mask NTSC-U Virtual Console WAD at hand.'],
    world: ['Install the world', 'Download <a href="./#world-package">ootxmm.apworld</a> into Archipelago’s <code>custom_worlds</code> folder, then restart the launcher.'],
    yaml: ['Make your player file', 'Make a <a href="./#settings">YAML on the hub</a> and send it to your organizer. You connect with the name you choose.'],
    ownyaml: ['Collect player files', 'Make your <a href="./#settings">YAML on the hub</a> and collect one from each player. Names must be unique.'],
    generate: ['Generate the game', 'Put the YAMLs in Archipelago’s <code>Players</code> folder and select <strong>Generate</strong>. Extract the ZIP from <code>output</code> into a new folder.'],
    build: ['Build the patches', 'Download <a href="https://github.com/Decryptu/ootmm-decrypted/releases/latest/download/ootxmm-host.zip">ootxmm-host.zip</a> and extract it to a short folder such as <code>C:\\ootxmm-host</code>. Double-click <strong>Host Setup.cmd</strong> inside it. Select the folder you extracted in step 5, then your ROMs. Answer <strong>Yes</strong> if anyone plays on Dolphin. Send each player their <code>.ootmm</code> file; Dolphin players get theirs from the <code>Dolphin</code> folder. Never send ROMs. Your own ROM is already built: the <code>.z64</code> with your name (Dolphin: the one in the <code>Dolphin</code> folder). '+detail('host-preparation')+'.'],
    web: ['Start the server', 'Upload the <code>AP_….zip</code> that Archipelago’s <strong>Generate</strong> put in its <code>output</code> folder (not the patches) on <a href="https://archipelago.gg/uploads">archipelago.gg</a> and select <strong>Create Room</strong>. Share the address and port.'],
    local: ['Start the server', 'In the Archipelago launcher, select <strong>Host</strong> and choose the <code>AP_….zip</code> from Archipelago’s <code>output</code> folder. Keep the window open. '+detail('start-the-server')+'.'],
    patch: ['Get your patch', 'Get your <code>.ootmm</code> file, the server address and any password from your organizer.'],
    rom: ['Make your ROM', 'On <a href="https://ootmm.com/gen/v33.0">OoTMM v33.0</a>, select your two ROMs, set <strong>Generator Mode → Patch</strong>, choose your <code>.ootmm</code> and select <strong>Generate</strong>. Never generate a normal seed there: it cannot connect.'],
    keywad: ['Make your Dolphin game', 'In the Archipelago launcher, type <strong>Dolphin</strong> in the search box and open <strong>OOTxMM Dolphin Setup</strong>. Choose the <code>.z64</code> made from your Dolphin patch (hosts: the one in the <code>Dolphin</code> folder, not the BizHawk one). When it asks for the key, choose your <code>keys.bin</code> or 16-byte key, then your own Majora’s Mask WAD. It writes a patched <code>.wad</code> next to your <code>.z64</code>.'],
    keyplay: ['Start the game', 'In Dolphin, select <strong>File → Open</strong> and open the patched <code>.wad</code> next to your <code>.z64</code> (not your original WAD). Do this each time you play. Load a save file.'],
    menuwad: ['Install Majora’s Mask', 'In Dolphin, select <strong>Tools → Install WAD to Wii Menu</strong> and choose your own Majora’s Mask WAD.'],
    wad: ['Patch the installed game', 'In the Archipelago launcher, type <strong>Dolphin</strong> in the search box and open <strong>OOTxMM Dolphin Setup</strong>. Choose the <code>.z64</code> made from your Dolphin patch (hosts: the one in the <code>Dolphin</code> folder, not the BizHawk one). When it asks for the key, select <strong>Cancel</strong>.'],
    menuplay: ['Start the game', 'Once only: <strong>Tools → Perform Online System Update → United States</strong>. Then <strong>Tools → Load Wii System Menu</strong> and open the Majora’s Mask channel. Never open your original <code>.wad</code> afterwards: that reinstalls the unpatched game. Load a save file.'],
    lua: ['Start BizHawk', 'Open your <code>.z64</code> in BizHawk. In <strong>Tools → Lua Console</strong>, open <code>data/lua/connector_bizhawk_generic.lua</code> from your Archipelago folder.'],
    pj64play: ['Start Project64', 'Open your <code>.z64</code> in Luna’s Project64. No Lua script or debugger setup is needed.'],
    client: ['Connect', 'In the Archipelago launcher, open <strong>BizHawk Client</strong>. Enter the server address and port, select <strong>Connect</strong>, then enter your name.'],
    pj64client: ['Connect', 'In the Archipelago launcher, open <strong>OOTxMM Project64 Client</strong>. Enter the server address and port, select <strong>Connect</strong>, then enter your name. Its log should show <code>Connected to the game</code>.'],
    dclient: ['Connect', 'In the Archipelago launcher, open <strong>OOTxMM Dolphin Client</strong>. Enter the server address and port, select <strong>Connect</strong>, then enter your name. Its log should show <code>Connected to the game</code>.'],
    play: ['Play', 'Load a save file. Items arrive once you are in game. Save in game to keep your progress. '+detail('troubleshooting', 'Problems?')]
  };
  function ids() {
    const dolphin = state.emulator === 'dolphin';
    const pj64 = state.emulator === 'pj64';
    const emuStep = dolphin ? 'dolphin' : (pj64 ? 'pj64' : 'bizhawk');
    const playSteps = dolphin
      ? (state.wiikey === 'key' ? ['keywad', 'keyplay', 'dclient'] : ['menuwad', 'wad', 'menuplay', 'dclient'])
      : (pj64 ? ['pj64play', 'pj64client'] : ['lua', 'client']);
    return ['install', emuStep, 'world', ...(state.role === 'join'
      ? ['yaml', 'patch']
      : ['ownyaml', 'generate', 'build', state.hosting]), ...(state.role === 'join' ? ['rom'] : []), ...playSteps, 'play'];
  }
  function progress() {
    const active = ids();
    const done = active.filter(id => state.checked[id]).length;
    document.querySelector('#setup-progress').max = active.length;
    document.querySelector('#setup-progress').value = done;
    document.querySelector('#setup-count').textContent = `${done} of ${active.length} steps complete`;
    document.querySelector('#setup-done').hidden = done !== active.length;
    root.querySelectorAll('[data-step]').forEach(input => input.closest('li').classList.toggle('is-complete', input.checked));
  }
  function render() {
    document.querySelector('#setup-hosting').hidden = state.role === 'join';
    document.querySelector('#setup-wiikey').hidden = state.emulator !== 'dolphin';
    document.querySelector('#setup-steps').innerHTML = ids().map((id, i) => `<li><label class="setup-step-title"><input type="checkbox" data-step="${id}" ${state.checked[id] ? 'checked' : ''}><span><small>STEP ${i + 1}</small><strong>${steps[id][0]}</strong></span></label><div class="setup-step-body"><p>${steps[id][1]}</p></div></li>`).join('');
    progress();
  }
  root.addEventListener('change', event => {
    const input = event.target;
    if (input.matches('input[type="radio"]')) { state[input.name] = input.value; render(); }
    if (input.matches('[data-step]')) { state.checked[input.dataset.step] = input.checked; progress(); }
    save();
  });
  document.querySelector('#setup-reset').addEventListener('click', () => { state.checked = {}; render(); save(); });
  const reference = document.querySelector('#setup-reference');
  function openReference() {
    if (location.hash && reference.querySelector(`[id="${CSS.escape(location.hash.slice(1))}"]`)) reference.open = true;
  }
  document.addEventListener('click', event => {
    if (event.target.closest('[data-reference]')) reference.open = true;
  });
  window.addEventListener('hashchange', openReference);
  for (const name of Object.keys(choices)) root.querySelector(`input[name="${name}"][value="${state[name]}"]`).checked = true;
  render();
  save();
  root.hidden = false;
  openReference();
})();
