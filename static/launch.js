// TaskFlow 1.4, launch part: the rule form with several conditions and actions, and forms that show only the
// boxes the chosen option needs (share links, QR codes).
(function () {
  'use strict';

  // ----- a select with data-picks shows only the [data-pick] boxes of its form that name the chosen value
  document.querySelectorAll('form').forEach(form => {
    if (form.id === 'ruleForm') return;
    const sel = form.querySelector('select[data-picks]');
    if (!sel) return;
    const sync = () => form.querySelectorAll('[data-pick]').forEach(el => {
      const on = el.dataset.pick.split(' ').includes(sel.value);
      el.hidden = !on;
      el.querySelectorAll('input, select, textarea').forEach(i => { i.disabled = !on; });
    });
    sel.addEventListener('change', sync);
    sync();
  });

  // ----- automation rules: rows of conditions and actions
  const rule = document.getElementById('ruleForm');
  if (!rule) return;
  const trig = rule.querySelector('[name=trigger_kind]');
  const syncTrigger = () => rule.querySelectorAll('[data-show-when]').forEach(l => {
    l.hidden = l.dataset.showWhen !== trig.value;
  });
  trig.addEventListener('change', syncTrigger);
  syncTrigger();

  const syncRow = row => {
    const kind = row.querySelector('[data-kind]').value;
    row.querySelectorAll('[data-for]').forEach(box => { box.hidden = !box.dataset.for.split(' ').includes(kind); });
  };
  rule.querySelectorAll('[data-rows]').forEach(part => {
    const tpl = part.querySelector('template'), add = part.querySelector('[data-add]'), max = +part.dataset.max || 5;
    const count = () => part.querySelectorAll('.rule-row').length;
    const addRow = () => {
      if (count() >= max) return;
      const row = tpl.content.firstElementChild.cloneNode(true);
      part.insertBefore(row, add);
      row.querySelector('[data-kind]').addEventListener('change', () => syncRow(row));
      row.querySelector('[data-remove]').addEventListener('click', () => { row.remove(); add.hidden = false; });
      syncRow(row);
      add.hidden = count() >= max;
      const first = row.querySelector('select, input');
      if (first && part.dataset.started) first.focus();
    };
    add.addEventListener('click', addRow);
    if (part.dataset.start) addRow();
    part.dataset.started = '1';
  });
  rule.addEventListener('submit', () => {
    rule.querySelectorAll('.rule-row').forEach(row => {
      const kind = row.querySelector('[data-kind]').value;
      const box = [...row.querySelectorAll('[data-for]')].find(x => x.dataset.for.split(' ').includes(kind));
      row.querySelector('input[type=hidden]').value = box ? box.value : '';
    });
  });
})();
