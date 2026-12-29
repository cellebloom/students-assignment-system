/* Course detail page: assignments and members (T14, T15). */
(function (window, $) {
  'use strict';

  var courseId = window.COURSE_ID;
  var isTeacher = window.IS_TEACHER;
  var statusText = { draft: '草稿', published: '已发布', closed: '已关闭', archived: '已归档' };
  var lateText = { reject: '截止后拒绝', mark_late: '标记迟交', allow: '允许' };

  var assignmentToPublish = null;
  var exactMatchLabels = { zero: '自动记零分', resubmit: '自动要求重交' };

  function loadAssignments() {
    Api.get('/api/v1/courses/' + courseId + '/assignments/', { page_size: 100 })
      .then(function (data) {
        var rows = data.items || [];
        if (!rows.length) {
          $('#assignment-rows').html('<tr><td colspan="5" class="text-muted">暂无作业</td></tr>');
          return;
        }
        var html = rows.map(function (item) {
          var detailUrl = '/assignments/' + item.id + '/';
          var availability = item.availability_label || statusText[item.status] || item.status;
          var availabilityTone = availability === '已截止' ? 'red' : 'muted';
          var actions = '<a class="btn btn-sm btn-outline-primary" href="' + detailUrl + '">查看</a>';
          if (isTeacher && item.status === 'draft') {
            actions += ' <button class="btn btn-sm btn-outline-success btn-publish" data-id="' + item.id +
              '" data-treatment="' + Api.escape(item.exact_match_treatment || '') + '">发布</button>';
          }
          return '<tr class="assignment-row position-relative">' +
            '<td><a class="assignment-title stretched-link" href="' + detailUrl + '">' + Api.escape(item.title) + '</a>' +
              (isTeacher && exactMatchLabels[item.exact_match_treatment] ?
                '<div class="small text-muted">全文相同时' + exactMatchLabels[item.exact_match_treatment] + '</div>' : '') + '</td>' +
            '<td>' + Api.escape(Api.formatDateTime(item.deadline, false)) + '</td>' +
            '<td><span class="status-pill ' + availabilityTone + '">' + Api.escape(availability) + '</span></td>' +
            '<td>' + Api.escape(lateText[item.late_policy] || item.late_policy) + '</td>' +
            '<td class="text-end">' + actions + '</td>' +
            '</tr>';
        }).join('');
        $('#assignment-rows').html(html);
      })
      .catch(function (err) { Api.showAlert('#assignment-alert', err.message); });
  }

  var memberPage = 1;

  function loadMembers(page) {
    $('#member-prev, #member-next').prop('disabled', true);
    Api.get('/api/v1/courses/' + courseId + '/members/', { page: page || memberPage, page_size: 20 })
      .then(function (data) {
        memberPage = data.page;
        var pages = Math.max(1, Math.ceil(data.total / data.page_size));
        $('#member-page-info').text('共 ' + data.total + ' 人 · 第 ' + data.page + ' / ' + pages + ' 页');
        $('#member-prev').prop('disabled', data.page <= 1);
        $('#member-next').prop('disabled', data.page >= pages);
        var rows = data.items || [];
        if (!rows.length) {
          $('#member-rows').html('<tr><td colspan="5" class="text-muted">暂无成员</td></tr>');
          return;
        }
        var html = rows.map(function (item) {
          var actions = '';
          if (isTeacher && item.status === 'active') {
            actions = '<button class="btn btn-sm btn-outline-danger btn-remove-member" data-user="' + item.user_id + '">移出</button>';
          } else if (isTeacher && item.status !== 'active') {
            actions = '<button class="btn btn-sm btn-outline-success btn-restore-member" data-username="' +
              Api.escape(item.username) + '" data-role="' + Api.escape(item.member_role) + '">恢复</button>';
          }
          return '<tr>' +
            '<td>' + Api.escape(item.username) + '</td>' +
            '<td>' + Api.escape(item.display_name) + '</td>' +
            '<td>' + (item.member_role === 'assistant' ? '助教' : '学生') + '</td>' +
            '<td>' + (item.status === 'active' ? '已加入' : item.status === 'left' ? '已退课' : '已移出') + '</td>' +
            '<td class="text-end">' + actions + '</td>' +
            '</tr>';
        }).join('');
        $('#member-rows').html(html);
      })
      .catch(function (err) { Api.showAlert('#assignment-alert', err.message); });
  }

  $(function () {
    loadAssignments();
    if (!isTeacher) return;
    loadMembers();
    $('#member-prev').on('click', function () { loadMembers(memberPage - 1); });
    $('#member-next').on('click', function () { loadMembers(memberPage + 1); });

    $(document).on('click', '.btn-publish', function () {
      assignmentToPublish = $(this).data('id');
      var treatment = $(this).data('treatment') || '';
      $('#publish-assignment-title').text('发布作业 · ' + $(this).closest('tr').find('.assignment-title').text());
      $('#new-exact-match-treatment').val(treatment);
      $('#new-exact-match').prop('checked', Boolean(treatment)).trigger('change');
      Api.hideAlert('#publish-assignment-error');
      $('#publish-assignment-modal').modal('show');
    });

    $('#publish-assignment-form').on('submit', function (event) {
      event.preventDefault();
      Api.hideAlert('#publish-assignment-error');
      var automatic = $('#new-exact-match').is(':checked');
      var treatment = automatic ? $('#new-exact-match-treatment').val() : '';
      if (automatic && !treatment) {
        Api.showAlert('#publish-assignment-error', '请选择自动处理方式');
        return;
      }
      $('#btn-confirm-publish').prop('disabled', true);
      Api.post('/api/v1/assignments/' + assignmentToPublish + '/publish/', { confirm: true, exact_match_treatment: treatment })
        .then(function (data) {
          $('#publish-assignment-modal').modal('hide');
          Api.showAlert('#assignment-alert', '发布成功，应交人数 ' + data.recipient_count, 'success');
          loadAssignments();
        })
        .catch(function (err) { Api.showAlert('#publish-assignment-error', err.message); })
        .always(function () { $('#btn-confirm-publish').prop('disabled', false); });
    });

    $(document).on('click', '.btn-remove-member', function () {
      if (!confirm('确认将该成员移出课程？历史提交与成绩会保留，重新加入时会恢复原成员记录。')) { return; }
      var userId = $(this).data('user');
      Api.del('/api/v1/courses/' + courseId + '/members/' + userId + '/')
        .then(function () { loadMembers(); })
        .catch(function (err) { Api.showAlert('#assignment-alert', err.message); });
    });

    $(document).on('click', '.btn-restore-member', function () {
      Api.post('/api/v1/courses/' + courseId + '/members/', {
        username: $(this).data('username'),
        member_role: $(this).data('role')
      }).then(function () { loadMembers(); })
        .catch(function (err) { Api.showAlert('#assignment-alert', err.message); });
    });

    $('#member-form').on('submit', function (event) {
      event.preventDefault();
      Api.post('/api/v1/courses/' + courseId + '/members/', {
        username: ($('#member-username').val() || '').trim(),
        member_role: $('#member-role').val()
      }).then(function () { loadMembers(); $('#member-username').val(''); })
        .catch(function (err) { Api.showAlert('#assignment-alert', err.message); });
    });

    $('#btn-new-assignment').on('click', function () {
      Api.hideAlert('#assignment-form-error');
      $('#assignment-modal').modal('show');
    });

    $('#new-exact-match').on('change', function () {
      $('#new-exact-match-options').toggleClass('d-none', !this.checked);
    });

    $('#btn-save-assignment').on('click', function () {
      Api.hideAlert('#assignment-form-error');
      var title = ($('#new-title').val() || '').trim();
      var description = ($('#new-description').val() || '').trim();
      var attachment = document.getElementById('new-attachment').files[0];
      if (!title) {
        Api.showAlert('#assignment-form-error', '请填写作业标题');
        return;
      }
      if (!description && !attachment) {
        Api.showAlert('#assignment-form-error', '请填写文字要求或上传作业附件');
        return;
      }
      if (!$('#new-deadline').val()) {
        Api.showAlert('#assignment-form-error', '请选择截止时间');
        return;
      }
      if (attachment && attachment.size > 10 * 1024 * 1024) {
        Api.showAlert('#assignment-form-error', '作业附件不能超过 10MB');
        return;
      }
      var payload = {
        title: title,
        description: description,
        deadline: $('#new-deadline').val(),
        allowed_extensions: ($('#new-extensions').val() || '').split(',').map(function (s) { return s.trim(); }).filter(Boolean),
        max_file_size_mb: Number($('#new-max-size').val() || 10),
        late_policy: $('#new-late-policy').val(),
        allow_resubmit: $('#new-allow-resubmit').is(':checked')
      };
      if (!payload.allowed_extensions.length) {
        Api.showAlert('#assignment-form-error', '请至少填写一种学生提交允许的扩展名');
        return;
      }
      if (!document.getElementById('new-max-size').checkValidity()) {
        Api.showAlert('#assignment-form-error', '学生提交上限必须为 1 至 100MB 的整数');
        return;
      }
      var formData = new FormData();
      Object.keys(payload).forEach(function (key) {
        if (Array.isArray(payload[key])) {
          payload[key].forEach(function (value) { formData.append(key, value); });
        } else {
          formData.append(key, payload[key]);
        }
      });
      if (attachment) { formData.append('attachment', attachment); }
      $('#btn-save-assignment').prop('disabled', true).text('保存中…');
      Api.post('/api/v1/courses/' + courseId + '/assignments/', formData, { form: true })
        .then(function () {
          $('#assignment-modal').modal('hide');
          $('#new-title, #new-description, #new-attachment, #new-deadline').val('');
          Api.showAlert('#assignment-alert', '草稿已保存，点击“发布”后学生即可查看作业内容和附件', 'success');
          loadAssignments();
        })
        .catch(function (err) {
          var details = [];
          function collect(value) {
            if (typeof value === 'string') { details.push(value); }
            else if (value && typeof value === 'object') { Object.keys(value).forEach(function (key) { collect(value[key]); }); }
          }
          collect(err.fields);
          Api.showAlert('#assignment-form-error', err.message + (details.length ? '：' + details.join('；') : ''));
        })
        .always(function () { $('#btn-save-assignment').prop('disabled', false).text('保存草稿'); });
    });
  });
})(window, jQuery);
