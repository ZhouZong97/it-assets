document.addEventListener('DOMContentLoaded', () => {
  const weekdayNames = ['一', '二', '三', '四', '五', '六', '日'];

  function createButton(text, className, title) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = className;
    button.textContent = text;
    if (title) button.setAttribute('aria-label', title);
    return button;
  }

  document.querySelectorAll('select').forEach(select => {
    const shell = document.createElement('div');
    shell.className = 'ui-select-shell';
    const trigger = createButton('', 'ui-select-trigger');
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    const caption = document.createElement('span');
    caption.className = 'ui-select-caption';
    const arrow = document.createElement('span');
    arrow.className = 'ui-control-chevron';
    arrow.setAttribute('aria-hidden', 'true');
    trigger.append(caption, arrow);
    const menu = document.createElement('div');
    menu.className = 'ui-select-menu';
    menu.setAttribute('role', 'listbox');
    menu.hidden = true;
    shell.append(trigger, menu);
    select.insertAdjacentElement('afterend', shell);
    select.classList.add('ui-native-hidden');
    select.tabIndex = -1;
    select.setAttribute('aria-hidden', 'true');

    const close = () => {
      menu.hidden = true;
      trigger.setAttribute('aria-expanded', 'false');
    };
    const place = () => {
      const rect = trigger.getBoundingClientRect();
      const width = Math.max(rect.width, 150);
      menu.style.width = width + 'px';
      menu.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)) + 'px';
      menu.style.top = (rect.bottom + menu.offsetHeight + 8 <= window.innerHeight ? rect.bottom + 5 : Math.max(8, rect.top - menu.offsetHeight - 5)) + 'px';
    };
    const sync = () => {
      caption.textContent = select.selectedOptions[0]?.textContent || '';
      menu.querySelectorAll('[role="option"]').forEach(option => {
        option.setAttribute('aria-selected', String(option.dataset.value === select.value));
      });
      trigger.classList.remove('ui-invalid');
    };
    Array.from(select.options).forEach(option => {
      const item = createButton(option.textContent, 'ui-select-option');
      item.dataset.value = option.value;
      item.setAttribute('role', 'option');
      item.addEventListener('click', () => {
        select.value = option.value;
        sync();
        close();
        select.dispatchEvent(new Event('change', { bubbles: true }));
      });
      menu.append(item);
    });
    sync();
    trigger.addEventListener('click', () => {
      menu.hidden = !menu.hidden;
      trigger.setAttribute('aria-expanded', String(!menu.hidden));
      if (!menu.hidden) {
        place();
        const selected = menu.querySelector('[aria-selected="true"]');
        (selected || menu.querySelector('button'))?.focus();
      }
    });
    trigger.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        trigger.click();
      }
    });
    menu.addEventListener('keydown', event => {
      const items = Array.from(menu.querySelectorAll('button'));
      const index = items.indexOf(document.activeElement);
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus();
      }
      if (event.key === 'Escape') {
        close();
        trigger.focus();
      }
    });
    document.addEventListener('click', event => {
      if (!shell.contains(event.target)) close();
    });
    select.addEventListener('change', sync);
    select.addEventListener('invalid', event => {
      event.preventDefault();
      trigger.classList.add('ui-invalid');
      menu.hidden = false;
      trigger.setAttribute('aria-expanded', 'true');
      place();
      trigger.focus();
    });
    window.addEventListener('resize', () => { if (!menu.hidden) place(); });
    window.addEventListener('scroll', event => { if (!menu.hidden && !menu.contains(event.target)) close(); }, true);
  });

  function dateFromValue(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return null;
    const parts = value.split('-').map(Number);
    const day = makeDate(parts[0], parts[1] - 1, parts[2]);
    return day.getFullYear() === parts[0] && day.getMonth() === parts[1] - 1 && day.getDate() === parts[2] ? day : null;
  }

  function makeDate(year, month, day) {
    const date = new Date(year, month, day, 12, 0, 0);
    date.setFullYear(year, month, day);
    return date;
  }

  function dateValue(day) {
    return [String(day.getFullYear()).padStart(4, '0'), String(day.getMonth() + 1).padStart(2, '0'), String(day.getDate()).padStart(2, '0')].join('-');
  }

  document.querySelectorAll('input[type="date"]').forEach(input => {
    const shell = document.createElement('div');
    shell.className = 'ui-date-shell';
    const trigger = createButton('', 'ui-date-trigger');
    trigger.setAttribute('aria-haspopup', 'dialog');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-label', input.dataset.dateLabel || '选择日期');
    const caption = document.createElement('span');
    caption.className = 'ui-date-caption';
    const icon = document.createElement('span');
    icon.className = 'ui-date-icon';
    icon.setAttribute('aria-hidden', 'true');
    trigger.append(caption, icon);
    const popup = document.createElement('div');
    popup.className = 'ui-date-popup';
    popup.setAttribute('role', 'dialog');
    popup.setAttribute('aria-label', '选择日期');
    popup.hidden = true;
    shell.append(trigger, popup);
    input.insertAdjacentElement('afterend', shell);
    input.classList.add('ui-native-hidden');
    input.tabIndex = -1;
    input.setAttribute('aria-hidden', 'true');
    let view = dateFromValue(input.value) || new Date();

    const sync = () => {
      caption.textContent = input.value || input.dataset.datePlaceholder || '请选择日期';
      caption.classList.toggle('ui-placeholder', !input.value);
    };
    const close = () => {
      popup.hidden = true;
      trigger.setAttribute('aria-expanded', 'false');
    };
    const setDate = day => {
      input.value = day ? dateValue(day) : '';
      input.dispatchEvent(new Event('change', { bubbles: true }));
      sync();
      close();
      trigger.focus();
    };
    const place = () => {
      const rect = trigger.getBoundingClientRect();
      const width = popup.offsetWidth;
      const height = popup.offsetHeight;
      popup.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)) + 'px';
      popup.style.top = (rect.bottom + height + 8 <= window.innerHeight ? rect.bottom + 6 : Math.max(8, rect.top - height - 6)) + 'px';
    };
    const render = () => {
      popup.replaceChildren();
      const manualRow = document.createElement('div');
      manualRow.className = 'ui-date-manual';
      const manualInput = document.createElement('input');
      manualInput.type = 'text';
      manualInput.inputMode = 'numeric';
      manualInput.placeholder = 'YYYY-MM-DD';
      manualInput.maxLength = 10;
      manualInput.value = input.value;
      manualInput.setAttribute('aria-label', '输入日期，格式为 YYYY-MM-DD');
      const manualApply = createButton('确定', 'ui-date-apply');
      const applyManual = () => {
        const day = dateFromValue(manualInput.value.trim());
        if (day) return setDate(day);
        manualInput.setCustomValidity('请输入有效日期，格式为 YYYY-MM-DD');
        manualInput.reportValidity();
      };
      manualInput.addEventListener('input', () => manualInput.setCustomValidity(''));
      manualInput.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
          event.preventDefault();
          applyManual();
        }
      });
      manualApply.addEventListener('click', applyManual);
      manualRow.append(manualInput, manualApply);
      const header = document.createElement('div');
      header.className = 'ui-date-header';
      const previousYear = createButton('«', 'ui-date-nav', '上一年');
      const previousMonth = createButton('‹', 'ui-date-nav', '上一月');
      const month = document.createElement('strong');
      month.textContent = view.getFullYear() + ' 年 ' + (view.getMonth() + 1) + ' 月';
      const nextMonth = createButton('›', 'ui-date-nav', '下一月');
      const nextYear = createButton('»', 'ui-date-nav', '下一年');
      header.append(previousYear, previousMonth, month, nextMonth, nextYear);
      [[previousYear, -12], [previousMonth, -1], [nextMonth, 1], [nextYear, 12]].forEach(([button, offset]) => {
        button.addEventListener('click', () => {
          view = makeDate(view.getFullYear(), view.getMonth() + offset, 1);
          render();
          place();
        });
      });
      const grid = document.createElement('div');
      grid.className = 'ui-date-grid';
      weekdayNames.forEach(name => {
        const cell = document.createElement('span');
        cell.className = 'ui-date-weekday';
        cell.textContent = name;
        grid.append(cell);
      });
      const start = (makeDate(view.getFullYear(), view.getMonth(), 1).getDay() + 6) % 7;
      const chosen = dateFromValue(input.value);
      const today = new Date();
      for (let index = 0; index < 42; index++) {
        const day = makeDate(view.getFullYear(), view.getMonth(), index - start + 1);
        const value = dateValue(day);
        const button = createButton(String(day.getDate()), 'ui-date-day', value);
        if (day.getMonth() !== view.getMonth()) button.classList.add('ui-date-outside');
        if (chosen && value === dateValue(chosen)) button.classList.add('ui-date-selected');
        if (value === dateValue(today)) button.classList.add('ui-date-today');
        button.addEventListener('click', () => setDate(day));
        grid.append(button);
      }
      const footer = document.createElement('div');
      footer.className = 'ui-date-footer';
      const todayButton = createButton('今天', 'ui-date-footer-button');
      const clearButton = createButton('清除', 'ui-date-footer-button');
      todayButton.addEventListener('click', () => setDate(new Date()));
      clearButton.addEventListener('click', () => setDate(null));
      footer.append(todayButton, clearButton);
      popup.append(manualRow, header, grid, footer);
    };
    sync();
    trigger.addEventListener('click', () => {
      if (!popup.hidden) return close();
      view = dateFromValue(input.value) || new Date();
      render();
      popup.hidden = false;
      trigger.setAttribute('aria-expanded', 'true');
      place();
    });
    input.addEventListener('change', sync);
    document.addEventListener('click', event => {
      if (!shell.contains(event.target)) close();
    });
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !popup.hidden) {
        close();
        trigger.focus();
      }
    });
    window.addEventListener('resize', () => { if (!popup.hidden) place(); });
    window.addEventListener('scroll', event => { if (!popup.hidden && !popup.contains(event.target)) close(); }, true);
  });
});
