$(function () {
  if (!window.IS_TEACHER) return;
  var base = '/api/v1/assignments/' + window.ASSIGNMENT_ID + '/plagiarism-tasks/';
  function show(data) {
    var lines = ['任务 #' + data.id + '：' + data.status, data.error || ''];
    data.items.forEach(function (x) { lines.push(x.name + '（' + x.student + '） ' + x.filename + ' v' + x.version_no + '：' + x.status + ' ' + x.error); });
    data.results.forEach(function (x) { lines.push(x.left.name + ' 与 ' + x.right.name + '：' + (x.score * 100).toFixed(2) + '%' + (x.flagged ? '（建议复核）' : '')); });
    $('#check-result').text(lines.join('\n'));
  }
  function fail(e) { $('#check-result').text(e.message || '请求失败'); }
  $('#run-check').on('click', function () {
    $('#run-check').prop('disabled', true);
    $('#check-result').text('正在提取文本并计算，请勿重复提交…');
    Api.post(base, {threshold: Number($('#threshold').val())})
      .then(function (data) { return Api.post('/api/v1/plagiarism-tasks/' + data.id + '/run/', {}); })
      .then(show).catch(fail).always(function () { $('#run-check').prop('disabled', false); });
  });
  $('#load-check').on('click', function () {
    Api.get(base).then(function (items) {
      if (!items.length) { $('#check-result').text('尚无查重任务'); return; }
      return Api.get('/api/v1/plagiarism-tasks/' + items[0].id + '/').then(show);
    }).catch(fail);
  });
});
