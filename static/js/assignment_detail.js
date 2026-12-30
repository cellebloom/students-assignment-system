/* Assignment detail page: student uploads and teacher submission review. */
(function (window, $) {
  'use strict';

  var assignmentId = window.ASSIGNMENT_ID;
  var isTeacher = window.IS_TEACHER;
  var statusText = { submitted: '已提交', late: '迟交', not_submitted: '未提交' };
  var submissionPage = 1;
  var progress = null;
  var gradeStatus = { draft: '已评分', published: '已发布', withdrawn: '待批改' };
  var reviewLabels = { confirmed: ['已认定抄袭', 'bg-danger'], pending: ['待复核', 'bg-warning text-dark'], dismissed: ['排除嫌疑', 'bg-success'] };

  function reviewBadge(item) {
    var label = reviewLabels[item.review_status];
    return label ? '<span class="badge ' + label[1] + '">' + label[0] + '</span>' : '—';
  }

  function loadGradingProgress() {
    if (!$('#grading-progress').length) return;
    Api.get('/api/v1/assignments/' + assignmentId + '/grades/publish/')
      .then(function (data) {
        progress = data;
        $('#zero-counts').text('应交 ' + data.required + ' 人，已交 ' + data.submitted + ' 人，未交 ' +
          data.missing + ' 人。将新增 ' + data.zero_candidates + ' 份零分草稿。');
        $('#close-zero').prop('disabled', false).toggle(!$('#reopen-form').length || data.zero_candidates > 0);

        $('#grading-progress').text('应交 ' + data.required + ' 人 · 已交 ' + data.submitted + ' 人 · 待批改 ' + data.ungraded +
          ' 人 · 待重交 ' + data.awaiting_resubmission + ' 人 · 重交逾期 ' + data.resubmission_overdue +
          ' 人 · 待补交 ' + data.makeup + ' 人 · 已评分待发布 ' + data.drafts + ' 人 · 已发布 ' + data.published + ' 人');
        $('#publish-all-grades').prop('disabled', data.all_published)
          .toggleClass('btn-success', !data.all_published)
          .toggleClass('btn-outline-secondary', data.all_published)
          .text(data.all_published ? '成绩已全部发布' : '统一发布成绩');
      }).catch(function (err) { Api.showAlert('#page-alert', err.message); });
  }
  var versionPage = 1;
  var selectedSubmissionId = null;
  var versionRequest = 0;

  function updatePager(prefix, data) {
    var pages = Math.max(1, Math.ceil(data.total / data.page_size));
    $('#' + prefix + '-page-info').text('共 ' + data.total + ' 条 · 第 ' + data.page + ' / ' + pages + ' 页');
    $('#' + prefix + '-prev').prop('disabled', data.page <= 1);
    $('#' + prefix + '-next').prop('disabled', data.page >= pages);
  }

  function loadSubmissions(page) {
    $('#submission-prev, #submission-next, #refresh-submissions').prop('disabled', true);
    $('#submission-rows').html('<tr><td colspan="8" class="text-muted p-3">加载中…</td></tr>');
    Api.get('/api/v1/assignments/' + assignmentId + '/submissions/', { page: page || 1, include_unsubmitted: true })
      .then(function (data) {
        submissionPage = data.page;
        updatePager('submission', data);
        var rows = data.items || [];
        $('#submission-rows').html(rows.length ? rows.map(function (item) {
          if (!item.submission_id) {
            return '<tr>' +
              '<td>' + Api.escape(item.student_name) + '</td>' +
              '<td>' + Api.escape(item.student_username) + '</td>' +
              '<td><span class="status-pill amber">未提交</span></td>' +
              '<td>—</td><td>' + (item.grade_score == null ? '—' : Api.escape(item.grade_score)) +
              (item.makeup ? ' · 待补交' : item.grade_status ? ' · ' + gradeStatus[item.grade_status] : '') +
              '</td><td>—</td><td>—</td><td>' +
              (item.can_grade ? '<a class="btn btn-sm btn-primary" href="/recipients/' + item.recipient_id +
                '/grade/">' + (item.grade_status ? '查看评分' : '评分') + '</a>' : '—') + '</td></tr>';
          }
          var latest = item.latest_version;
          var download = latest ? '/api/v1/versions/' + latest.version_id + '/download/' : '';
          var waiting = item.makeup || item.resubmission_status === 'waiting' || item.resubmission_status === 'overdue';
          var gradingLabel = gradeStatus[item.grade_status] || '待批改';
          if (waiting) {
            gradingLabel = item.makeup ? '待补交' : item.resubmission_status === 'overdue' ? '重交逾期' : '待重交';
          }
          var versionNote = waiting ? '原提交' :
            item.resubmission_status === 'received' ? '已重交（原 v' + item.resubmitted_from + '）' : '';
          return '<tr>' +
            '<td>' + Api.escape(item.student_name) + '</td>' +
            '<td>' + Api.escape(item.student_username) + '</td>' +
            '<td><strong>' + Api.escape(gradingLabel) + '</strong>' +
              (waiting && item.resubmit_deadline ? '<div class="small text-muted">' + (item.makeup ? '补交截止 ' : '重交截止 ') +
                Api.escape(Api.formatDateTime(item.resubmit_deadline, false)) + '</div>' : '') +
              (item.pending_appeal ? '<div class="small text-danger">待处理申诉</div>' : '') + '</td>' +
            '<td>' + reviewBadge(item) + '</td>' +
            '<td>' + Api.escape(waiting || item.grade_score == null ? '—' : item.grade_score) + '</td>' +
            '<td>' + (latest ? '<a href="' + download + '">' + Api.escape(latest.original_name) +
              '</a><div class="small text-muted">v' + Api.escape(latest.version_no) + ' · ' +
              Api.formatBytes(latest.file_size) + '</div>' +
              (versionNote ? '<div class="small text-primary">' + Api.escape(versionNote) + '</div>' : '') : '暂无有效文件') + '</td>' +
            '<td>' + Api.escape(Api.formatDateTime(item.latest_submitted_at)) +
              (item.status === 'late' ? ' <span class="status-pill red">迟交</span>' : '') + '</td>' +
            '<td class="text-nowrap">' + (latest ? '<a class="btn btn-sm btn-outline-primary me-1" href="' +
              download + '">下载作业</a>' : '') +
            (latest && !waiting ? '<a class="btn btn-sm btn-primary me-1" href="/versions/' + latest.version_id + '/grade/">批改</a>' : '') +
            '<button type="button" class="btn btn-sm btn-outline-secondary view-versions" data-submission-id="' +
              item.submission_id + '">历史版本</button></td></tr>';
        }).join('') : '<tr><td colspan="8" class="text-muted p-3">暂无应交学生或提交记录</td></tr>');
      })
      .catch(function (err) {
        $('#submission-rows').html('<tr><td colspan="8" class="text-muted p-3">加载失败，请点击“刷新提交”重试</td></tr>');
        Api.showAlert('#page-alert', err.message);
      })
      .always(function () { $('#refresh-submissions').prop('disabled', false); });
  }

  function loadMySubmissionHistory() {
    Api.get('/api/v1/assignments/' + assignmentId + '/submissions/me/')
      .then(function (data) {
        if (data && data.submission_id) {
          loadVersions(data.submission_id);
        } else {
          $('#version-rows').html('<tr><td colspan="6" class="text-muted p-3">暂无提交版本</td></tr>');
        }
      })
      .catch(function (err) {
        $('#version-rows').html('<tr><td colspan="6" class="text-muted p-3">历史版本未加载，请刷新页面重试</td></tr>');
        Api.showAlert('#page-alert', err.message);
      });
  }

  function loadVersions(submissionId, page) {
    selectedSubmissionId = submissionId;
    var request = ++versionRequest;
    $('#version-card').removeClass('d-none');
    $('#version-prev, #version-next').prop('disabled', true);
    $('#version-rows').html('<tr><td colspan="6" class="text-muted p-3">加载中…</td></tr>');
    Api.get('/api/v1/submissions/' + submissionId + '/versions/', { page: page || 1 })
      .then(function (data) {
        if (request !== versionRequest) { return; }
        versionPage = data.page;
        updatePager('version', data);
        var rows = data.items || [];
        if (!rows.length) {
          $('#version-rows').html('<tr><td colspan="6" class="text-muted p-3">暂无提交版本</td></tr>');
          return;
        }
        var html = rows.map(function (item) {
          return '<tr>' +
            '<td>v' + Api.escape(item.version_no) + '</td>' +
            '<td>' + Api.escape(item.original_name) + '</td>' +
            '<td>' + Api.formatBytes(item.file_size) + '</td>' +
            '<td>' + (item.is_late ? '是' : '否') + '</td>' +
            '<td>' + Api.escape(Api.formatDateTime(item.submitted_at)) + '</td>' +
            '<td class="text-end"><a class="btn btn-sm btn-outline-secondary" href="/api/v1/versions/' + item.version_id + '/download/">下载</a>' +
            (isTeacher && item.is_valid ? ' <a class="btn btn-sm btn-primary" href="/versions/' + item.version_id + '/grade/">批改</a>' : '') + '</td>' +
            '</tr>';
        }).join('');
        $('#version-rows').html(html);
      })
      .catch(function (err) {
        if (request !== versionRequest) { return; }
        $('#version-rows').html('<tr><td colspan="6" class="text-muted p-3">版本加载失败，请重试</td></tr>');
        Api.showAlert('#page-alert', err.message);
      });
  }

  function loadStats() {
    $('#refresh-stats').prop('disabled', true);
    Api.get('/api/v1/assignments/' + assignmentId + '/submission-stats/')
      .then(function (data) {
        $('#stats-body').html(
          '<div class="row text-center">' +
          '<div class="col"><div class="fs-5">' + Api.escape(data.recipient_count) + '</div><small class="text-muted">应交</small></div>' +
          '<div class="col"><div class="fs-5">' + Api.escape(data.required_submitted_count) + '</div><small class="text-muted">应交已交</small></div>' +
          '<div class="col"><div class="fs-5">' + Api.escape(data.not_submitted_count) + '</div><small class="text-muted">未交</small></div>' +
          '<div class="col"><div class="fs-5">' + Api.escape(data.late_count) + '</div><small class="text-muted">迟交</small></div>' +
          '<div class="col"><div class="fs-5">' + (Math.round((data.submission_rate || 0) * 1000) / 10) + '%</div><small class="text-muted">提交率</small></div>' +
          '<div class="col"><div class="fs-5">' + Api.escape(data.version_count) + '</div><small class="text-muted">版本数</small></div>' +
          '</div>' +
          (data.submitted_count > data.required_submitted_count
            ? '<p class="text-muted mt-3 mb-0">应交名单外另有 ' + Api.escape(data.submitted_count - data.required_submitted_count) + ' 人提交</p>'
            : '')
        );
      })
      .catch(function (err) {
        $('#stats-body').text('统计加载失败，请点击“刷新统计”重试');
        Api.showAlert('#page-alert', err.message);
      }).always(function () { $('#refresh-stats').prop('disabled', false); });
  }

  function toLocalInput(value) {
    var date = new Date(value);
    if (!value || isNaN(date.getTime())) { return ''; }
    var parts = {};
    new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
    }).formatToParts(date).forEach(function (part) { parts[part.type] = part.value; });
    return parts.year + '-' + parts.month + '-' + parts.day + 'T' + parts.hour + ':' + parts.minute;
  }

  function loadAssignmentForEdit() {
    return Api.get('/api/v1/assignments/' + assignmentId + '/').then(function (data) {
      $('#edit-title').val(data.title || '');
      $('#edit-description').val(data.description || '');
      $('#edit-deadline').val(toLocalInput(data.deadline));
      $('#edit-extensions').val((data.allowed_extensions || []).join(','));
      $('#edit-max-size').val(data.max_file_size_mb || 10);
      $('#edit-late-policy').val(data.late_policy || 'mark_late');
      $('#edit-allow-resubmit').prop('checked', Boolean(data.allow_resubmit));
      Api.hideAlert('#edit-assignment-error');
      $('#edit-assignment-modal').modal('show');
    }).catch(function (err) { Api.showAlert('#page-alert', err.message); });
  }

  $(function () {
    $('#btn-edit-assignment').on('click', function () { loadAssignmentForEdit(); });

    if (window.location.hash === '#edit' && $('#btn-edit-assignment').length) {
      history.replaceState(null, '', window.location.pathname + window.location.search);
      loadAssignmentForEdit();
    }
    $('#btn-save-assignment-edit').on('click', function () {
      Api.hideAlert('#edit-assignment-error');
      var title = ($('#edit-title').val() || '').trim();
      if (!title) {
        Api.showAlert('#edit-assignment-error', '请填写作业标题');
        return;
      }
      if (!$('#edit-deadline').val()) {
        Api.showAlert('#edit-assignment-error', '请选择截止时间');
        return;
      }
      var extensions = ($('#edit-extensions').val() || '').split(',').map(function (s) { return s.trim(); }).filter(Boolean);
      if (!extensions.length) {
        Api.showAlert('#edit-assignment-error', '请至少填写一种学生提交允许的扩展名');
        return;
      }
      if (!$('#edit-max-size')[0].checkValidity()) {
        Api.showAlert('#edit-assignment-error', '学生提交上限必须为 1 至 100MB 的整数');
        return;
      }
      var payload = {
        title: title,
        description: ($('#edit-description').val() || '').trim(),
        deadline: $('#edit-deadline').val(),
        allowed_extensions: extensions,
        max_file_size_mb: Number($('#edit-max-size').val() || 10),
        late_policy: $('#edit-late-policy').val(),
        allow_resubmit: $('#edit-allow-resubmit').is(':checked')
      };
      $('#btn-save-assignment-edit').prop('disabled', true).text('保存中…');
      Api.patch('/api/v1/assignments/' + assignmentId + '/', payload)
        .then(function () {
          $('#edit-assignment-modal').modal('hide');
          Api.showAlert('#page-alert', '草稿已保存', 'success');
          window.location.reload();
        })
        .catch(function (err) { Api.showAlert('#edit-assignment-error', err.message); })
        .always(function () {
          $('#btn-save-assignment-edit').prop('disabled', false).text('保存修改');
        });
    });

    $('#btn-close-assignment').on('click', function () {
      if (!confirm('确认关闭该已发布作业？关闭后学生端不再接收提交。')) { return; }
      $(this).prop('disabled', true);
      Api.post('/api/v1/assignments/' + assignmentId + '/close/', {})
        .then(function () {
          Api.showAlert('#page-alert', '作业已关闭', 'success');
          window.location.reload();
        })
        .catch(function (err) {
          $(this).prop('disabled', false);
          Api.showAlert('#page-alert', err.message);
        });
    });

    $('#version-prev').on('click', function () { loadVersions(selectedSubmissionId, versionPage - 1); });
    $('#version-next').on('click', function () { loadVersions(selectedSubmissionId, versionPage + 1); });
    if (isTeacher) {
      if ($('#stats-body').length) {
        $('#refresh-stats').on('click', loadStats);
        loadStats();
      }
      if (!$('#submission-rows').length) return;
      loadSubmissions();
      if ($('#grading-progress').length) loadGradingProgress();
      $('#publish-all-grades').on('click', function () {
        if (!progress || progress.all_published) return;
        if (!progress.drafts) {
          Api.showAlert('#page-alert', progress.published ? '暂无新的成绩可发布。' : '还没有批改完成的成绩。', 'info');
          return;
        }
        if (!confirm('确认统一发布 ' + progress.drafts + ' 份成绩？仍有 ' + progress.ungraded + ' 人待批改。')) return;
        $(this).prop('disabled', true);
        Api.post('/api/v1/assignments/' + assignmentId + '/grades/publish/', {})
          .then(function (data) {
            Api.showAlert('#page-alert', '已统一发布 ' + data.count + ' 份成绩', 'success');
            loadSubmissions(1);
          }).catch(function (err) { Api.showAlert('#page-alert', err.message); })
          .always(loadGradingProgress);
      });
      $('#refresh-submissions').on('click', function () { loadSubmissions(); if ($('#grading-progress').length) loadGradingProgress(); });
      $('#submission-prev').on('click', function () { loadSubmissions(submissionPage - 1); });
      $('#submission-next').on('click', function () { loadSubmissions(submissionPage + 1); });
      $('#submission-rows').on('click', '.view-versions', function () {
        $('#versions-heading').text($(this).closest('tr').find('td').first().text() + '的作业历史版本');
        loadVersions($(this).data('submission-id'), 1);
        document.getElementById('version-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
      return;
    }
    if ($('#version-card').length) loadMySubmissionHistory();

    $('#upload-form').on('submit', function (event) {
      event.preventDefault();
      var input = document.getElementById('upload-file');
      if (!input.files || !input.files.length) {
        Api.showAlert('#page-alert', '请选择要上传的文件');
        return;
      }
      var formData = new FormData();
      formData.append('file', input.files[0]);
      $('#btn-upload').prop('disabled', true).text('上传中…');
      Api.post('/api/v1/assignments/' + assignmentId + '/submissions/', formData, { form: true })
        .then(function () { window.location.reload(); })
        .catch(function (err) {
          if (err.code === 'ASSIGNMENT_CLOSED' || err.code === 'RESUBMIT_NOT_ALLOWED') {
            window.location.reload();
            return;
          }
          Api.showAlert('#page-alert', err.message);
          $('#btn-upload').prop('disabled', false).text('上传作业');
        });
    });
  });
})(window, jQuery);
