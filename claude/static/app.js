'use strict';

let stores = [];
let allCategories = [];
let activeCategory = null;  // null = All
let searchQuery = '';

async function init() {
  const [s, cats] = await Promise.all([
    fetch('/api/stores').then(r => r.json()),
    fetch('/api/categories').then(r => r.json()),
    loadGroceryList(),
  ]);
  stores = s;
  allCategories = cats;

  const sel = document.getElementById('pfStore');
  sel.innerHTML = stores.map(s =>
    `<option value="${s.id}">${esc(s.name)}</option>`
  ).join('');

  renderStoreToggles();
  renderCategoryTabs();
  await loadComparison();
  loadScrapeInfo();

  // Search on Enter
  document.getElementById('searchInput').addEventListener('keydown', e => {
    if (e.key === 'Enter') doSearch();
  });
}

// ── grocery list ─────────────────────────────────────────────────────────────

async function loadGroceryList() {
  const items = await fetch('/api/grocery-list').then(r => r.json());
  renderList(items);
}

function renderList(items) {
  const ul = document.getElementById('groceryList');
  if (!items.length) {
    ul.innerHTML = '<li class="gl-empty">No items yet — add one below.</li>';
  } else {
    ul.innerHTML = items.map(i => `
      <li>
        <span class="gl-name" title="${esc(i.item_name)}">${esc(i.item_name)}</span>
        <span class="gl-qty">${i.quantity}${i.unit ? ' ' + esc(i.unit) : ''}</span>
        <button onclick="removeItem(${i.id})" title="Remove">\xd7</button>
      </li>
    `).join('');
  }

  // keep manual price item selector in sync
  const sel = document.getElementById('pfItem');
  const prev = sel ? sel.value : '';
  if (sel) {
    sel.innerHTML = items.map(i =>
      `<option value="${i.id}">${esc(i.item_name)}</option>`
    ).join('');
    if (prev) sel.value = prev;
  }
}

async function addItem() {
  const nameEl = document.getElementById('addName');
  const qtyEl  = document.getElementById('addQty');
  const unitEl = document.getElementById('addUnit');
  const name = nameEl.value.trim();
  if (!name) { nameEl.focus(); return; }

  const resp = await fetch('/api/grocery-list', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item_name: name, quantity: parseFloat(qtyEl.value) || 1, unit: unitEl.value.trim() || null }),
  });

  if (resp.ok) {
    nameEl.value = '';
    qtyEl.value  = '1';
    unitEl.value = '';
    nameEl.focus();
    await loadGroceryList();
    await loadComparison();
  } else {
    const e = await resp.json().catch(() => ({}));
    showStatus('sidebarStatus', e.detail || 'Could not add item', 'error');
  }
}

async function removeItem(id) {
  await fetch(`/api/grocery-list/${id}`, { method: 'DELETE' });
  await loadGroceryList();
  await loadComparison();
}

async function clearList() {
  if (!confirm('Remove all items from the grocery list?')) return;
  await fetch('/api/grocery-list', { method: 'DELETE' });
  await loadGroceryList();
  await loadComparison();
}

// ── XLS/CSV import ────────────────────────────────────────────────────────────

async function importXLS(input) {
  const file = input.files[0];
  if (!file) return;

  showStatus('sidebarStatus', 'Uploading…', 'info');
  const form = new FormData();
  form.append('file', file);

  try {
    const r = await fetch('/api/grocery-list/upload-xlsx', { method: 'POST', body: form });
    const d = await r.json();
    input.value = '';
    if (r.ok) {
      showStatus('sidebarStatus', `Imported ${d.added} of ${d.total} item(s)`, d.added ? 'success' : 'error');
      if (d.added) {
        await loadGroceryList();
        await loadComparison();
      }
    } else {
      showStatus('sidebarStatus', d.detail || 'Import failed', 'error');
    }
  } catch {
    showStatus('sidebarStatus', 'Import failed — check console', 'error');
    input.value = '';
  }
}

// ── store visibility ──────────────────────────────────────────────────────────

function getEnabledStores() {
  try {
    const saved = JSON.parse(localStorage.getItem('enabledStores') || 'null');
    if (Array.isArray(saved)) return new Set(saved);
  } catch {}
  return new Set(stores.map(s => s.id));
}

function renderStoreToggles() {
  const enabled = getEnabledStores();
  document.getElementById('storeToggles').innerHTML = stores.map(s => `
    <label class="store-toggle">
      <input type="checkbox" ${enabled.has(s.id) ? 'checked' : ''}
             onchange="toggleStore(${s.id}, this.checked)">
      ${esc(s.name)}
    </label>`).join('');
}

function toggleStore(id, on) {
  const set = getEnabledStores();
  if (on) set.add(id); else set.delete(id);
  localStorage.setItem('enabledStores', JSON.stringify([...set]));
  loadComparison();
}

// ── search ──────────────────────────────────────────────────────────────────

function doSearch() {
  searchQuery = document.getElementById('searchInput').value.trim();
  loadComparison();
}

function clearSearch() {
  searchQuery = '';
  document.getElementById('searchInput').value = '';
  loadComparison();
}

// ── category tabs ───────────────────────────────────────────────────────────

function renderCategoryTabs() {
  const container = document.getElementById('categoryTabs');
  if (!allCategories.length) {
    container.innerHTML = '';
    return;
  }

  const totalCount = allCategories.reduce((sum, c) => sum + c.count, 0);
  const allTab = `<span class="cat-tab ${activeCategory === null ? 'active' : ''}" onclick="selectCategory(null)">All <span class="cat-count">${totalCount}</span></span>`;
  const tabs = allCategories.map(c =>
    `<span class="cat-tab ${activeCategory === c.name ? 'active' : ''}" onclick="selectCategory('${esc(c.name)}')">${esc(c.name)} <span class="cat-count">${c.count}</span></span>`
  ).join('');
  container.innerHTML = allTab + tabs;
}

function selectCategory(cat) {
  activeCategory = cat;
  renderCategoryTabs();
  loadComparison();
}

// ── comparison table ──────────────────────────────────────────────────────────

async function loadComparison() {
  const data = await fetch('/api/comparison').then(r => r.json());

  // Filter items by search query and category
  let filtered = data.items || [];
  if (searchQuery) {
    const q = searchQuery.toLowerCase();
    filtered = filtered.filter(item =>
      item.grocery_item.item_name.toLowerCase().includes(q)
    );
  }
  if (activeCategory) {
    filtered = filtered.filter(item =>
      item.grocery_item.category === activeCategory
    );
  }

  // Recalculate store totals for filtered items
  const store_totals = data.stores.map(s => {
    let total = 0;
    let missing = 0;
    for (const item of filtered) {
      const p = item.prices.find(p => p.store_id === s.id);
      if (p && !p.unavailable) {
        total += p.price * item.grocery_item.quantity;
      } else {
        missing++;
      }
    }
    return { store_id: s.id, store_name: s.name, total: Math.round(total * 100) / 100, missing_items: missing };
  });

  renderTable({ stores: data.stores, items: filtered, store_totals });
}

function renderTable({ stores: cols, items, store_totals }) {
  const container = document.getElementById('tableContainer');

  if (!items || !items.length) {
    container.innerHTML = '<p class="empty-state">Add items to your grocery list to see price comparisons.</p>';
    return;
  }

  const enabled = getEnabledStores();
  const visIdx = cols.reduce((acc, s, i) => { if (enabled.has(s.id)) acc.push(i); return acc; }, []);
  const visCols = visIdx.map(i => cols[i]);

  const headerCells = visCols.map(s =>
    `<th><a href="${esc(s.pickup_url)}" target="_blank" rel="noopener noreferrer">${esc(s.name)}&thinsp;&uarr;</a></th>`
  ).join('');

  const bodyRows = items.map(({ grocery_item: gi, prices }) => {
    const visPrices = visIdx.map(i => prices[i]);
    const amounts = visPrices.filter(p => !p.unavailable).map(p => p.price);
    const minPrice = amounts.length ? Math.min(...amounts) : null;

    const cells = visPrices.map(p => {
      if (p.unavailable) return `<td class="price-cell"><span class="na">—</span></td>`;
      const cls = (minPrice !== null && p.price === minPrice) ? 'price-cell cheapest' : 'price-cell';
      const tip = p.product_name ? ` title="${esc(p.product_name)}"` : '';
      return `<td class="${cls}"${tip}><span class="amount">$${p.price.toFixed(2)}</span></td>`;
    }).join('');

    const qtyNote = (gi.quantity !== 1 || gi.unit)
      ? ` <span class="qty-note">\xd7${gi.quantity}${gi.unit ? ' ' + esc(gi.unit) : ''}</span>`
      : '';
    const catBadge = gi.category
      ? ` <span class="qty-note" style="background:#eef0ee;padding:1px 5px;border-radius:8px;font-size:0.7rem;">${esc(gi.category)}</span>`
      : '';
    return `<tr><td class="item-col">${esc(gi.item_name)}${qtyNote}${catBadge}</td>${cells}</tr>`;
  }).join('');

  const visTotals = visIdx.map(i => store_totals[i]);
  const totAmounts = visTotals.filter(t => t.total > 0).map(t => t.total);
  const minTotal = totAmounts.length ? Math.min(...totAmounts) : null;

  const footCells = visTotals.map(t => {
    const cls = (minTotal !== null && t.total === minTotal) ? 'cheapest' : '';
    const missing = t.missing_items ? `<span class="missing">${t.missing_items} missing</span>` : '';
    return `<td class="price-cell ${cls}"><span class="amount">${t.total > 0 ? '$' + t.total.toFixed(2) : '—'}</span>${missing}</td>`;
  }).join('');

  container.innerHTML = `
    <table>
      <thead><tr><th>Item</th>${headerCells}</tr></thead>
      <tbody>${bodyRows}</tbody>
      <tfoot><tr><td>Total</td>${footCells}</tr></tfoot>
    </table>`;
}

// ── manual price entry ────────────────────────────────────────────────────────

async function addManualPrice() {
  const grocery_item_id = parseInt(document.getElementById('pfItem').value);
  const store_id        = parseInt(document.getElementById('pfStore').value);
  const price           = parseFloat(document.getElementById('pfPrice').value);
  const size            = document.getElementById('pfSize').value.trim() || null;
  const unit            = document.getElementById('pfUnit').value.trim() || null;

  if (!grocery_item_id || !(price > 0)) {
    showStatus('pfStatus', 'Select a grocery item and enter a positive price', 'error');
    return;
  }

  const resp = await fetch('/api/prices/manual', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ grocery_item_id, store_id, price, unit, size }),
  });

  if (resp.ok) {
    showStatus('pfStatus', 'Price saved', 'success');
    ['pfPrice', 'pfSize', 'pfUnit'].forEach(id => {
      document.getElementById(id).value = '';
    });
    await loadComparison();
  } else {
    const e = await resp.json().catch(() => ({}));
    showStatus('pfStatus', e.detail || 'Save failed', 'error');
  }
}

// ── Kroger refresh ────────────────────────────────────────────────────────────

async function refreshKroger() {
  const btn = document.getElementById('btnKroger');
  btn.disabled = true;
  showStatus('sidebarStatus', "Fetching from Kroger API…", 'info');

  try {
    const resp = await fetch('/api/prices/refresh/kroger', { method: 'POST' });
    const data = await resp.json();
    if (resp.ok) {
      showStatus('sidebarStatus', `Updated ${data.updated} product(s) from Ralph's`, 'success');
      await loadComparison();
    } else {
      showStatus('sidebarStatus', data.detail || 'Kroger API error', 'error');
    }
  } catch {
    showStatus('sidebarStatus', 'Request failed', 'error');
  } finally {
    btn.disabled = false;
  }
}

// ── Refresh All (Playwright + Kroger) ────────────────────────────────────────

async function refreshAll() {
  const btn = document.getElementById('btnAll');
  btn.disabled = true;
  showStatus('sidebarStatus', 'Scraping prices… this takes ~30s', 'info');

  const [scrapeResp, krogerResp] = await Promise.allSettled([
    fetch('/api/prices/refresh/scrape', { method: 'POST' }),
    fetch('/api/prices/refresh/kroger', { method: 'POST' }),
  ]);

  const msgs = [];

  if (scrapeResp.status === 'fulfilled' && scrapeResp.value.ok) {
    const d = await scrapeResp.value.json();
    const storeLines = Object.entries(d.stores || {}).map(([s, n]) => `${s}: ${n}`).join(', ');
    if (d.updated > 0) msgs.push(`Scraped ${d.updated} prices (${storeLines})`);
  }

  if (krogerResp.status === 'fulfilled' && krogerResp.value.ok) {
    const d = await krogerResp.value.json();
    if (d.updated > 0) msgs.push(`Ralph's: ${d.updated} from Kroger API`);
  } else if (krogerResp.status === 'fulfilled') {
    const d = await krogerResp.value.json().catch(() => ({}));
    if (d.detail && d.detail.includes('credentials')) msgs.push("Ralph's: Kroger API key needed");
  }

  btn.disabled = false;
  if (msgs.length) {
    showStatus('sidebarStatus', msgs.join(' \xb7 '), 'success');
  } else {
    showStatus('sidebarStatus', 'No prices updated — check console for errors', 'error');
  }
  await loadComparison();
}

async function loadScrapeInfo() {
  try {
    const data = await fetch('/api/prices/refresh/status').then(r => r.json());
    const auto = data.automated.map(s => `✓ ${s.name}`).join(', ');
    const manual = data.manual_only.map(s => `✗ ${s.name}`).join(', ');
    let html = `<b>Auto:</b> ${auto}<br><b>Manual entry:</b> ${manual}`;
    if (data.scheduler) {
      html += `<br><b>Next auto-scrape:</b> ${data.scheduler.next_run}`;
    }
    document.getElementById('scrapeInfo').innerHTML = html;
  } catch { /* ignore */ }
}

// ── helpers ───────────────────────────────────────────────────────────────────

document.getElementById('xlsFile').addEventListener('change', function () { importXLS(this); });

document.getElementById('addName').addEventListener('input', async function () {
  const q = this.value.trim();
  if (q.length < 2) return;
  try {
    const products = await fetch(`/api/products/search?q=${encodeURIComponent(q)}`).then(r => r.json());
    const dl = document.getElementById('productSuggestions');
    dl.innerHTML = products.map(p => `<option value="${esc(p.name)}">`).join('');
  } catch { /* ignore */ }
});

document.getElementById('addName').addEventListener('keydown', e => {
  if (e.key === 'Enter') addItem();
});

function showStatus(id, msg, type) {
  const el = document.getElementById(id);
  el.textContent = msg;
  el.className = `status ${type}`;
  if (type !== 'info') setTimeout(() => { el.className = 'status'; }, 5000);
}

function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

// ── Full WF Scrape with progress ──────────────────────────────────────────

let _scrapeTimer = null;

async function fullScrape() {
  const btn = document.getElementById('btnFullScrape');
  btn.disabled = true;
  document.getElementById('scrapeProgress').style.display = 'block';
  showStatus('sidebarStatus', 'Full Whole Foods scrape started…', 'info');

  // Start polling for progress
  _pollProgress();
  _scrapeTimer = setInterval(_pollProgress, 2000);

  try {
    const resp = await fetch('/api/prices/refresh/scrape-full', { method: 'POST' });
    const d = await resp.json();
    const storeLines = Object.entries(d.stores || {}).map(([s, n]) => `${s}: ${n}`).join(', ');
    showStatus('sidebarStatus', `Done! ${d.updated} prices updated (${storeLines})`, 'success');
  } catch (e) {
    showStatus('sidebarStatus', 'Scrape failed — check server logs', 'error');
  } finally {
    clearInterval(_scrapeTimer);
    _scrapeTimer = null;
    btn.disabled = false;
    document.getElementById('scrapeProgress').style.display = 'none';
    await loadComparison();
  }
}

async function _pollProgress() {
  try {
    const p = await fetch('/api/prices/scrape-progress').then(r => r.json());
    if (p.active && p.total > 0) {
      const pct = Math.round((p.done / p.total) * 100);
      document.getElementById('progressFill').style.width = pct + '%';
      document.getElementById('progressText').textContent = `${p.done} / ${p.total} — ${p.item}`;
    }
  } catch { /* ignore */ }
}

init();
