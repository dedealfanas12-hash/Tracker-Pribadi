import re, sys
SRC = '/home/claude/index.orig.html'
OUT = '/home/claude/index.html'
c = open(SRC, encoding='utf-8').read()

def must_replace(text, old, new, label):
    n = text.count(old)
    assert n == 1, f'[{label}] expected exactly 1 match, found {n}'
    return text.replace(old, new)

def replace_slice(text, start, end, new, label):
    assert text.count(start) == 1, f'[{label}] start marker count={text.count(start)}'
    assert text.count(end) == 1, f'[{label}] end marker count={text.count(end)}'
    i, j = text.index(start), text.index(end)
    assert i < j, f'[{label}] start after end'
    return text[:i] + new + text[j:]

# ---------------------------------------------------------------- R1: storage + sync meta
R1 = r"""  var APP_VERSION = 'v2026.12.16-a';
  var SYNCMETA_KEY = 'pundi-syncmeta';
  // syncMeta remembers, per device, which cloud version this device last synced with and whether it has edits the
  // cloud hasn't received yet. So opening the app on a second device only asks "which data to keep?" when BOTH sides
  // really changed independently - not every time the cloud is simply newer.
  var syncMeta = { uid: null, lastSynced: null, dirty: false };
  var lastPushTs = 0;

  function writeSyncMeta(){ return localSet(SYNCMETA_KEY, JSON.stringify(syncMeta)); }

  function loadState(){
    return Promise.all([localGet(STORAGE_KEY), localGet(SYNCMETA_KEY)]).then(function(r){
      state = r[0] ? JSON.parse(r[0]) : deepClone(SEED);
      var m = null;
      try { m = r[1] ? JSON.parse(r[1]) : null; } catch(e){ m = null; }
      syncMeta = m || { uid: null, lastSynced: null, dirty: stateHasContent(state) };
    }).then(afterLoad);
  }
  function afterLoad(){
    renderAll();
    localSet(STORAGE_KEY, JSON.stringify(state));
    // Without cloud sync, refresh crypto prices right away. With cloud sync, wait until sign-in / the cloud copy has
    // settled first (see setupAuth + attachFirestoreListener) so fresh prices never look like a "data conflict".
    if (!firebaseEnabled) refreshCryptoPrices(true);
  }

  function pushStateToCloud(user){
    var json = JSON.stringify(state);
    var ts = Date.now();
    lastPushTs = ts;
    return firestoreDocRef(user).set({ data: json, updatedAt: ts }).then(function(){
      if (ts === lastPushTs){
        syncMeta = { uid: user.uid, lastSynced: ts, dirty: false };
        writeSyncMeta();
      }
    }).catch(function(e){
      console.error('Gagal sinkron ke cloud', e);
      setSyncStatus('Gagal sinkron ke cloud (' + e.message + ') — perubahan tetap tersimpan lokal.');
    });
  }

  function saveState(){
    var json = JSON.stringify(state);
    localSet(STORAGE_KEY, json); // always keep a fast local copy too, even when signed in
    syncMeta.dirty = true;
    writeSyncMeta();
    if (firebaseEnabled && firebaseUser && firestoreDocReady){
      pushStateToCloud(firebaseUser);
    }
    return Promise.resolve();
  }

"""
c = replace_slice(c, "  function loadState(){", "  /* ================= Google sign-in + Firestore sync (optional) ================= */", R1, 'R1')

# ---------------------------------------------------------------- R2: cloud listener
R2 = r"""  // Compare two states ignoring prices that CoinGecko refreshes automatically (not user-entered data).
  function comparableState(s){
    var x = JSON.parse(JSON.stringify(s));
    (x.portofolio || []).forEach(function(a){
      if (resolveCoingeckoId(a.coingeckoId) || a.kategori === 'Crypto') delete a.hargaKini;
    });
    return JSON.stringify(x);
  }
  function adoptCloudState(cloudDataStr, cloudTs, user){
    state = JSON.parse(cloudDataStr);
    syncMeta = { uid: user.uid, lastSynced: cloudTs || null, dirty: false };
    writeSyncMeta();
  }
  function attachFirestoreListener(user){
    firestoreDocReady = false;
    setSyncStatus('Menyambungkan ke cloud...');
    var isFirstSnapshot = true;
    firestoreUnsub = firestoreDocRef(user).onSnapshot(function(doc){
      var data = doc.exists ? doc.data() : null;
      var cloudDataStr = (data && data.data) ? data.data : null;
      var cloudTs = (data && data.updatedAt) ? data.updatedAt : 0;
      var wasFirst = isFirstSnapshot;
      if (wasFirst && syncMeta.uid && syncMeta.uid !== user.uid){
        // this device last synced with a different Google account
        syncMeta = { uid: user.uid, lastSynced: null, dirty: stateHasContent(state) };
      }
      if (!cloudDataStr){
        // no cloud copy yet for this account - seed it with whatever is on this device
        pushStateToCloud(user);
      } else if (!wasFirst){
        adoptCloudState(cloudDataStr, cloudTs, user); // live update from another device, or the echo of our own write
      } else {
        var same = comparableState(state) === comparableState(JSON.parse(cloudDataStr));
        if (same || !syncMeta.dirty){
          adoptCloudState(cloudDataStr, cloudTs, user);
        } else if (syncMeta.lastSynced !== null && syncMeta.lastSynced === cloudTs){
          pushStateToCloud(user); // cloud unchanged since our last sync -> our newer local edits simply go up
        } else {
          var pakaiCloud = confirm(
            'Ditemukan data budget di cloud (akun ' + user.email + ') DAN di perangkat ini, dan isinya berbeda.\n\n' +
            'Tekan OK untuk PAKAI DATA CLOUD (data di perangkat ini akan ditimpa).\n' +
            'Tekan Batal untuk PAKAI DATA DI PERANGKAT INI (data cloud akan ditimpa dengan ini).'
          );
          if (pakaiCloud) adoptCloudState(cloudDataStr, cloudTs, user); else pushStateToCloud(user);
        }
      }
      isFirstSnapshot = false;
      firestoreDocReady = true;
      renderAll();
      localSet(STORAGE_KEY, JSON.stringify(state));
      setSyncStatus('Tersinkron dengan akun ' + user.email + '.');
      if (wasFirst) refreshCryptoPrices(true);
    }, function(err){
      console.error('Firestore listen error', err);
      setSyncStatus('Gagal tersambung ke cloud (' + err.message + ') — cek koneksi internet.');
      refreshCryptoPrices(true);
    });
  }
"""
c = replace_slice(c, "  function attachFirestoreListener(user){", "  function setupAuth(){", R2 + "\n", 'R2')

# ---------------------------------------------------------------- R3: signed-out -> refresh prices
c = must_replace(c,
"        setSyncStatus('Data tersimpan otomatis di perangkat ini.');\n      }\n    });\n  }",
"        setSyncStatus('Data tersimpan otomatis di perangkat ini.');\n        refreshCryptoPrices(true);\n      }\n    });\n  }", 'R3')

# ---------------------------------------------------------------- R4: crypto resolve + refresh
R4 = r"""  /* ---- Crypto price refresh (CoinGecko) ---- */
  var cryptoRefreshInFlight = false, cryptoRefreshQueued = false;
  var COIN_INDEX = null;
  var COIN_ALIASES = { 'binance coin': 'binancecoin', 'ether': 'ethereum', 'fetch ai': 'fetch-ai', 'fetch': 'fetch-ai', 'asi': 'fetch-ai', 'pol': 'matic-network' };
  function coinIndex(){
    if (COIN_INDEX) return COIN_INDEX;
    var idx = { byId: {}, byName: {}, bySymbol: {} };
    Array.prototype.forEach.call(document.querySelectorAll('#list-coingecko-id option'), function(o){
      var label = (o.textContent || '').trim();
      var m = /^(.*)\s\(([^)]+)\)$/.exec(label);
      var name = (m ? m[1] : label).toLowerCase();
      var sym = m ? m[2].toLowerCase() : '';
      idx.byId[o.value] = o.value;
      idx.byName[name] = o.value;
      if (sym) idx.bySymbol[sym] = o.value;
    });
    COIN_INDEX = idx;
    return idx;
  }
  // Tidy what the user typed into the CoinGecko ID field: lower-case, hyphens, and map a known coin name/symbol to its ID.
  function resolveCoingeckoId(raw){
    var v = String(raw || '').trim().toLowerCase();
    if (!v) return '';
    var idx = coinIndex();
    if (idx.byId[v]) return v;
    var dashed = v.replace(/\s+/g, '-');
    if (idx.byId[dashed]) return dashed;
    if (idx.bySymbol[v]) return idx.bySymbol[v];
    if (idx.byName[v]) return idx.byName[v];
    if (COIN_ALIASES[v]) return COIN_ALIASES[v];
    return dashed; // unknown coin: trust the ID as typed
  }
  // Guess the ID from an asset NAME ("Solana", "SOL", "fet ai"...). exactOnly = whole name must be a known coin.
  function tebakCoinGeckoId(nama, exactOnly){
    var n = String(nama || '').trim().toLowerCase();
    if (!n) return '';
    var idx = coinIndex();
    if (idx.byId[n]) return idx.byId[n];
    if (idx.bySymbol[n]) return idx.bySymbol[n];
    if (idx.byName[n]) return idx.byName[n];
    if (COIN_ALIASES[n]) return COIN_ALIASES[n];
    if (exactOnly) return '';
    var tokens = n.split(/[^a-z0-9.\-]+/).filter(Boolean);
    for (var i = 0; i < tokens.length; i++){
      var t = tokens[i];
      if (idx.byId[t]) return idx.byId[t];
      if (idx.bySymbol[t]) return idx.bySymbol[t];
      if (idx.byName[t]) return idx.byName[t];
      if (COIN_ALIASES[t]) return COIN_ALIASES[t];
    }
    return '';
  }
  function resolveAssetCoinId(a){
    var explicit = resolveCoingeckoId(a.coingeckoId);
    if (explicit) return explicit;
    if (a.kategori === 'Crypto') return tebakCoinGeckoId(a.nama);
    return '';
  }
  function setCryptoStatus(text, kind){
    var el = $('#refresh-crypto-status');
    if (!el) return;
    el.textContent = text;
    el.style.color = kind === 'ok' ? 'var(--positive)' : (kind === 'error' ? 'var(--negative)' : (kind === 'warn' ? 'var(--brass)' : ''));
  }

  function refreshCryptoPrices(silent){
    var btn = $('#btn-refresh-crypto');
    if (typeof fetch !== 'function'){
      if (!silent) setCryptoStatus('Browser ini tidak mendukung pengambilan harga otomatis — isi Harga kini manual seperti biasa.', 'warn');
      return;
    }
    if (cryptoRefreshInFlight){ cryptoRefreshQueued = true; return; }
    var jobs = [], unresolved = [], wrongCat = [];
    state.portofolio.forEach(function(a){
      var cgId = resolveAssetCoinId(a);
      if (cgId) jobs.push({ assetId: a.id, nama: a.nama, cgId: cgId });
      else if (a.kategori === 'Crypto') unresolved.push(a.nama);
      else if (tebakCoinGeckoId(a.nama, true)) wrongCat.push(a.nama);
    });
    var warns = [];
    if (unresolved.length) warns.push('Koin belum dikenali: ' + unresolved.join(', ') + ' — buka Ubah lalu isi CoinGecko ID (mis. solana, bitcoin).');
    if (wrongCat.length) warns.push('Kategori belum Crypto: ' + wrongCat.join(', ') + ' — ubah kategorinya ke Crypto agar harga otomatis.');
    if (jobs.length === 0){
      if (warns.length) setCryptoStatus(warns.join(' '), 'warn');
      else if (!silent) setCryptoStatus('Belum ada aset Crypto. Tambah aset berkategori Crypto (nama seperti Solana/Bitcoin, atau isi CoinGecko ID).', 'warn');
      return;
    }
    var ids = Array.from(new Set(jobs.map(function(j){ return j.cgId; }))).join(',');
    cryptoRefreshInFlight = true;
    var originalLabel = btn ? btn.textContent : '';
    if (btn){ btn.disabled = true; btn.textContent = 'Memuat...'; }
    setCryptoStatus('Mengambil harga terbaru...', '');
    fetch('https://api.coingecko.com/api/v3/simple/price?ids=' + encodeURIComponent(ids) + '&vs_currencies=idr')
      .then(function(res){
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(function(data){
        var updated = [], notFound = [], changed = false;
        jobs.forEach(function(j){
          // Look the asset up again in the CURRENT state: cloud sync may have replaced the state objects while this
          // request was in flight, and an update applied to the old objects would silently vanish.
          var asset = state.portofolio.filter(function(x){ return x.id === j.assetId; })[0];
          if (!asset) return;
          var entry = data[j.cgId];
          if (entry && typeof entry.idr === 'number'){
            asset.hargaKini = entry.idr;
            if (!asset.coingeckoId) asset.coingeckoId = j.cgId; // remember the guessed ID
            updated.push(j.nama);
            changed = true;
          } else {
            notFound.push(j.nama + ' (' + j.cgId + ')');
          }
        });
        if (changed){
          renderDashboard();
          renderPortofolio();
          saveState();
        }
        var jam = new Date().toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit' });
        var parts = [];
        if (updated.length) parts.push('Harga diperbarui ' + jam + ' (CoinGecko): ' + updated.join(', ') + '.');
        if (notFound.length) warns.push('Tidak ditemukan di CoinGecko: ' + notFound.join(', ') + ' — cek CoinGecko ID.');
        setCryptoStatus(parts.concat(warns).join(' '), warns.length ? 'warn' : 'ok');
      })
      .catch(function(err){
        setCryptoStatus('Gagal mengambil harga dari CoinGecko (' + err.message + '). Coba lagi sebentar lagi, atau isi Harga kini manual.', 'error');
      })
      .finally(function(){
        cryptoRefreshInFlight = false;
        if (btn){ btn.disabled = false; btn.textContent = originalLabel; }
        if (cryptoRefreshQueued){ cryptoRefreshQueued = false; refreshCryptoPrices(true); }
      });
  }

"""
c = replace_slice(c, "  function refreshCryptoPrices(silent){", "  function resetPortofolioForm(){", R4, 'R4')

# ---------------------------------------------------------------- R5: portfolio form
c = must_replace(c, "        coingeckoId: $('#pf-coingecko-id').value.trim()",
"        coingeckoId: resolveCoingeckoId($('#pf-coingecko-id').value) || (($('#pf-kategori').value === 'Crypto') ? tebakCoinGeckoId($('#pf-nama').value) : '')", 'R5a')
c = must_replace(c, "      saveState();\n    });\n    $('#pf-cancel-btn').addEventListener('click', resetPortofolioForm);",
"      saveState();\n      refreshCryptoPrices(true);\n    });\n    $('#pf-cancel-btn').addEventListener('click', resetPortofolioForm);", 'R5b')
R5c = r"""  function setupPortofolioForm(){
    var form = $('#form-portofolio');
    // Typing a well-known coin (name, symbol or CoinGecko ID) while the category is still the default switches it to
    // Crypto, so the price refresh can't silently skip the asset.
    function autoPilihKategori(){
      var sel = $('#pf-kategori');
      if (sel.value !== 'Reksa Dana') return;
      var byId = coinIndex().byId[resolveCoingeckoId($('#pf-coingecko-id').value)];
      var byName = tebakCoinGeckoId($('#pf-nama').value, true);
      if (byId || byName) sel.value = 'Crypto';
    }
    $('#pf-nama').addEventListener('input', autoPilihKategori);
    $('#pf-coingecko-id').addEventListener('input', autoPilihKategori);
"""
c = must_replace(c, "  function setupPortofolioForm(){\n    var form = $('#form-portofolio');\n", R5c, 'R5c')

# ---------------------------------------------------------------- R6: version label
c = must_replace(c, '<footer class="app-footer" id="sync-status-footer">Data tersimpan otomatis di perangkat ini.</footer>',
'<footer class="app-footer" id="sync-status-footer">Data tersimpan otomatis di perangkat ini.</footer>\n  <div id="app-version" style="text-align:center;color:var(--steel-dim);font-size:11px;padding:0 0 10px;"></div>', 'R6a')
c = must_replace(c, "document.addEventListener('DOMContentLoaded', function(){\n    setupTabs();",
"document.addEventListener('DOMContentLoaded', function(){\n    var vEl = $('#app-version'); if (vEl) vEl.textContent = 'Versi ' + APP_VERSION;\n    setupTabs();", 'R6b')

# ---------------------------------------------------------------- R7: service worker registration (auto-reload on update)
OLD7 = """if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('./sw.js').catch(function (e) {
        console.warn('Service worker gagal didaftarkan (aplikasi tetap jalan seperti biasa, hanya tanpa mode offline):', e);
      });
    });
  }"""
NEW7 = r"""if ('serviceWorker' in navigator) {
    var hadController = !!navigator.serviceWorker.controller;
    var reloadedForUpdate = false;
    // When a newer version of the app takes over from an older cached one, reload once so the fresh version is on screen
    // (skipped while you're typing in a field).
    navigator.serviceWorker.addEventListener('controllerchange', function () {
      if (!hadController || reloadedForUpdate) return;
      var el = document.activeElement;
      if (el && /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return;
      reloadedForUpdate = true;
      window.location.reload();
    });
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('./sw.js').then(function (reg) {
        reg.update();
      }).catch(function (e) {
        console.warn('Service worker gagal didaftarkan (aplikasi tetap jalan seperti biasa, hanya tanpa mode offline):', e);
      });
    });
  }"""
c = must_replace(c, OLD7, NEW7, 'R7')

# ---------------------------------------------------------------- R8: charts (css, html, js, snapshot)
CSS8 = r"""  /* ---------- Bar chart (category over/under budget) ---------- */
  .bar-row{ display:grid; grid-template-columns:128px 1fr 58px; gap:10px; align-items:center; padding:8px 0; border-bottom:1px solid var(--rule); }
  .bar-row:last-child{ border-bottom:none; }
  .bar-label{ font-size:12.5px; color:var(--paper); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .bar-label small{ display:block; color:var(--steel); font-size:11px; }
  .bar-track{ height:10px; background:var(--rule); border-radius:5px; overflow:hidden; }
  .bar-fill{ height:100%; border-radius:5px; }
  .bar-fill.under{ background:var(--positive); }
  .bar-fill.over{ background:var(--negative); }
  .bar-fill.warn{ background:var(--brass); }
  .bar-pct{ text-align:right; font-family:var(--font-mono); font-size:12px; font-variant-numeric:tabular-nums; }
  .bar-legend{ display:flex; gap:14px; flex-wrap:wrap; font-size:11.5px; color:var(--steel); margin-top:12px; }
  .bar-legend i{ display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:5px; vertical-align:middle; }

  /* ---------- Misc ---------- */"""
c = must_replace(c, "  /* ---------- Misc ---------- */", CSS8, 'R8-css')

HTML8 = """    <div class="card">
      <h2 class="section-title">Grafik realisasi kategori<small>Periode berjalan, diurutkan dari yang paling boros</small></h2>
      <div id="budget-chart"></div>
      <div class="bar-legend"><span><i style="background:var(--positive)"></i>Dalam budget</span><span><i style="background:var(--negative)"></i>Melebihi budget</span></div>
    </div>

    <div class="card">
      <h2 class="section-title">Paling sering melebihi budget<small id="freq-sub">Berdasarkan periode tercatat</small></h2>
      <div id="budget-freq"></div>
      <div class="bar-legend"><span><i style="background:var(--negative)"></i>Sering (&ge; 50% periode)</span><span><i style="background:var(--brass)"></i>Kadang-kadang</span></div>
    </div>

    <div class="card">
      <h2 class="section-title">Tambah kategori baru</h2>"""
c = must_replace(c, """    <div class="card">
      <h2 class="section-title">Tambah kategori baru</h2>""", HTML8, 'R8-html')

JS8 = r"""  /* ================= Charts: which categories go over budget ================= */
  function renderBudgetChart(){
    var el = $('#budget-chart');
    if (!el) return;
    var rows = state.kategori.map(function(k){
      var akt = aktualPerKategori(k.id);
      var pct = k.budget > 0 ? akt / k.budget : (akt > 0 ? 1 : 0);
      return { nama: k.nama, akt: akt, budget: k.budget, pct: pct, over: akt > k.budget };
    });
    rows.sort(function(a, b){ return b.pct - a.pct; });
    el.innerHTML = rows.map(function(r){
      var w = Math.round(Math.min(100, r.pct * 100) * 10) / 10;
      return '<div class="bar-row">' +
        '<div class="bar-label" title="' + esc(r.nama) + '">' + esc(r.nama) + '<small>' + rupiah(r.akt) + ' / ' + rupiah(r.budget) + '</small></div>' +
        '<div class="bar-track"><div class="bar-fill ' + (r.over ? 'over' : 'under') + '" style="width:' + w + '%;"></div></div>' +
        '<div class="bar-pct" style="color:' + (r.over ? 'var(--negative)' : 'var(--positive)') + ';">' + pct1(r.pct) + '</div></div>';
    }).join('');
  }

  // How often each category has been over budget: every closed period carries a per-category snapshot (kategoriSnapshot),
  // and the running period is counted live.
  function hitungFrekuensiBoros(){
    var counts = {};
    function add(id, nama, over){
      if (!counts[id]) counts[id] = { nama: nama, over: 0, total: 0 };
      counts[id].total++;
      if (over) counts[id].over++;
    }
    var snaps = state.riwayat.map(function(r){ return r.kategoriSnapshot; }).filter(function(s){ return Array.isArray(s) && s.length; });
    snaps.forEach(function(s){ s.forEach(function(k){ add(k.id, k.nama, !!k.over); }); });
    state.kategori.forEach(function(k){ add(k.id, k.nama, aktualPerKategori(k.id) > k.budget); });
    return { counts: counts, periods: snaps.length + 1, closed: snaps.length };
  }
  function renderFrekuensiBoros(){
    var el = $('#budget-freq'), subEl = $('#freq-sub');
    if (!el) return;
    var res = hitungFrekuensiBoros();
    if (subEl) subEl.textContent = 'Berdasarkan ' + res.periods + ' periode (' + res.closed + ' tertutup + periode berjalan) — makin sering tutup periode, makin akurat';
    var rows = Object.keys(res.counts).map(function(id){
      var k = res.counts[id];
      return { nama: k.nama, over: k.over, total: k.total, pct: k.total ? k.over / k.total : 0 };
    }).filter(function(r){ return r.over > 0; }).sort(function(a, b){ return (b.pct - a.pct) || (b.over - a.over); });
    if (!rows.length){
      el.innerHTML = '<div class="empty-state">Belum ada kategori yang melebihi budget — pertahankan!</div>';
      return;
    }
    el.innerHTML = rows.map(function(r){
      var frequent = r.pct >= 0.5;
      var w = Math.round(r.pct * 1000) / 10;
      return '<div class="bar-row">' +
        '<div class="bar-label" title="' + esc(r.nama) + '">' + esc(r.nama) + '<small>' + r.over + ' dari ' + r.total + ' periode</small></div>' +
        '<div class="bar-track"><div class="bar-fill ' + (frequent ? 'over' : 'warn') + '" style="width:' + w + '%;"></div></div>' +
        '<div class="bar-pct" style="color:' + (frequent ? 'var(--negative)' : 'var(--brass)') + ';">' + pct1(r.pct) + '</div></div>';
    }).join('');
  }

  function renderAll(){"""
c = must_replace(c, "  function renderAll(){", JS8, 'R8-js')
c = must_replace(c, "  function renderBudget(){\n    var income = totalPemasukan();",
"  function renderBudget(){\n    renderBudgetChart();\n    renderFrekuensiBoros();\n    var income = totalPemasukan();", 'R8-hook')
c = must_replace(c, "        status: status, evaluasi: kesimpulanText(status)\n      });",
"""        status: status, evaluasi: kesimpulanText(status),
        kategoriSnapshot: state.kategori.map(function(k){
          var a = aktualPerKategori(k.id);
          return { id: k.id, nama: k.nama, budget: k.budget, aktual: a, over: a > k.budget };
        })
      });""", 'R8-snapshot')

open(OUT, 'w', encoding='utf-8').write(c)
print('patched OK ->', OUT, len(c), 'chars')
