document.addEventListener('DOMContentLoaded', () => {
  const filters = document.getElementById('asset-filters');
  if (filters) {
    const supplierField = filters.querySelector('.supplier-filter-field');
    const supplierToggle = filters.querySelector('#supplier-toggle');
    const supplierOptions = filters.querySelector('#supplier-options');
    if (supplierToggle) {
      const closeSuppliers = () => {
        supplierOptions.hidden = true;
        supplierToggle.setAttribute('aria-expanded', 'false');
      };
      supplierToggle.addEventListener('click', () => {
        supplierOptions.hidden = !supplierOptions.hidden;
        supplierToggle.setAttribute('aria-expanded', String(!supplierOptions.hidden));
      });
      document.addEventListener('click', event => {
        if (!supplierField.contains(event.target)) closeSuppliers();
      });
      document.addEventListener('keydown', event => {
        if (event.key === 'Escape') closeSuppliers();
      });
    }
    let supplierTimer;
    filters.querySelectorAll('[data-autosubmit]').forEach(input => input.addEventListener('change', () => {
      if (input.hasAttribute('data-supplier-checkbox')) {
        clearTimeout(supplierTimer);
        supplierTimer = setTimeout(() => filters.requestSubmit(), 450);
      } else {
        filters.requestSubmit();
      }
    }));
    const search = filters.querySelector('[data-autosubmit-text]');
    let timer;
    if (search) {
      search.addEventListener('input', event => {
        if (event.isComposing) return;
        clearTimeout(timer);
        timer = setTimeout(() => filters.requestSubmit(), 450);
      });
    }
  }
  const dialog = document.getElementById('asset-action-dialog');
  if (!dialog) return;
  const form = document.getElementById('asset-action-form');
  const kind = document.getElementById('action-kind');
  const city = document.getElementById('action-city');
  const assignee = document.getElementById('action-assignee');
  const issuedAt = document.getElementById('action-issued-at');
  const notes = document.getElementById('action-notes');
  const status = document.getElementById('action-status');
  const statusWrap = document.getElementById('action-status-wrap');
  const assigneeLabel = document.getElementById('action-assignee-label');
  document.querySelectorAll('.action-trigger').forEach(button => button.addEventListener('click', () => {
    const data = button.dataset;
    const action = data.action || (data.status === '空闲' ? '领用' : data.status === '领用' ? '归还' : '修改');
    form.action = `/assets/${encodeURIComponent(data.id)}/action`;
    kind.value = action;
    document.getElementById('action-return-to').value = data.location;
    document.getElementById('action-title').textContent = `${action}资产`;
    document.getElementById('action-submit').textContent = `确认${action}`;
    city.value = data.city;
    city.dispatchEvent(new Event('change', { bubbles: true }));
    assignee.value = data.assignee;
    issuedAt.value = data.issuedAt;
    issuedAt.dispatchEvent(new Event('change', { bubbles: true }));
    notes.value = data.notes;
    status.value = data.status;
    status.dispatchEvent(new Event('change', { bubbles: true }));
    statusWrap.hidden = action !== '修改';
    assignee.required = action === '领用' || action === '转交';
    assigneeLabel.firstChild.textContent = action === '归还' ? '归还前使用人 ' : action === '转交' ? '新使用人 ' : '领用人 ';
    assigneeLabel.querySelector('em').hidden = action === '归还';
    dialog.showModal();
  }));
  document.getElementById('action-close').addEventListener('click', () => dialog.close());
  document.getElementById('action-cancel').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
});
