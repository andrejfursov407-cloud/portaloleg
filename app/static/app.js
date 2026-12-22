(() => {
  const menuToggle = document.getElementById('menuToggle');
  const sidebar = document.getElementById('sidebar');
  if (menuToggle && sidebar) {
    menuToggle.addEventListener('click', () => sidebar.classList.toggle('open'));
    // Мобильное меню закрывается по нажатию вне него и по Escape
    document.addEventListener('click', e => {
      if (!sidebar.contains(e.target) && !menuToggle.contains(e.target)) sidebar.classList.remove('open');
    });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') sidebar.classList.remove('open'); });
  }

  // Поиск по таблицам, карточкам оборудования и сотрудников
  document.querySelectorAll('.table-wrap, .equipment-grid, .people-grid').forEach(box => {
    const items = [...box.querySelectorAll(box.matches('.table-wrap') ? 'tbody tr' : '.equipment-card, .person-card')];
    if (items.length < 2) return;
    const input = document.createElement('input');
    input.type = 'search';
    input.className = 'list-search';
    input.placeholder = 'Поиск по списку';
    input.setAttribute('aria-label', 'Поиск по списку');
    const empty = document.createElement('p');
    empty.className = 'muted';
    empty.textContent = 'Ничего не найдено. Измените запрос.';
    empty.hidden = true;
    const norm = s => s.toLocaleLowerCase('ru').replaceAll('ё', 'е');
    input.addEventListener('input', () => {
      const q = norm(input.value.trim());
      let found = 0;
      items.forEach(el => { const ok = norm(el.textContent).includes(q); el.style.display = ok ? '' : 'none'; if (ok) found++; });
      empty.hidden = found > 0;
    });
    box.before(input);
    box.after(empty);
  });

  // Защита от повторной отправки форм
  document.addEventListener('submit', e => {
    if (e.defaultPrevented) return;
    if (e.target.dataset.sent) { e.preventDefault(); return; }
    e.target.dataset.sent = '1';
  });
  window.addEventListener('pageshow', () => document.querySelectorAll('form[data-sent]').forEach(f => delete f.dataset.sent));

  const dateNode = document.getElementById('todayDate');
  if (dateNode) dateNode.textContent = new Intl.DateTimeFormat('ru-RU', {
    timeZone: 'Europe/Moscow', day: '2-digit', month: 'long', year: 'numeric'
  }).format(new Date());

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
  }

})();
