document.addEventListener('DOMContentLoaded', () => {
  const input = document.getElementById('csv-file');
  if (!input) return;
  const zone = document.getElementById('csv-dropzone');
  const info = document.getElementById('csv-file-info');
  const name = document.getElementById('csv-file-name');
  const size = document.getElementById('csv-file-size');
  const remove = document.getElementById('csv-file-remove');

  const showSelection = () => {
    const file = input.files && input.files[0];
    info.hidden = !file;
    if (!file) return;
    name.textContent = file.name;
    size.textContent = file.size >= 1024 * 1024
      ? (file.size / (1024 * 1024)).toFixed(2) + ' MB'
      : Math.max(1, Math.ceil(file.size / 1024)) + ' KB';
  };

  input.addEventListener('change', showSelection);
  remove.addEventListener('click', () => {
    input.value = '';
    showSelection();
    input.focus();
  });

  ['dragenter', 'dragover'].forEach(type => zone.addEventListener(type, event => {
    event.preventDefault();
    zone.classList.add('dragging');
  }));
  zone.addEventListener('dragleave', event => {
    if (!zone.contains(event.relatedTarget)) zone.classList.remove('dragging');
  });
  zone.addEventListener('drop', event => {
    event.preventDefault();
    zone.classList.remove('dragging');
    if (event.dataTransfer && event.dataTransfer.files.length) {
      input.files = event.dataTransfer.files;
      showSelection();
    }
  });
});
