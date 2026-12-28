/* Course list page: teacher creates a course (FR03). */
(function (window, $) {
  'use strict';

  var CODE_PATTERN = /^[A-Za-z0-9_-]{2,30}$/;

  function showError(message) {
    Api.showAlert('#course-form-error', message);
  }

  function collectFieldErrors(fields) {
    var details = [];
    function collect(value) {
      if (typeof value === 'string') { details.push(value); }
      else if (value && typeof value === 'object') {
        Object.keys(value).forEach(function (key) { collect(value[key]); });
      }
    }
    collect(fields);
    return details;
  }

  $(function () {
    var $button = $('#btn-save-course');
    if (!$button.length) { return; }

    $('#btn-new-course').on('click', function () {
      Api.hideAlert('#course-form-error');
      $('#course-modal').modal('show');
    });

    // Clear the error banner as soon as the teacher starts fixing the form.
    $('#course-modal').on('input', 'input', function () {
      Api.hideAlert('#course-form-error');
    });

    $('#course-modal').on('shown.bs.modal', function () {
      $('#new-course-code').trigger('focus');
    });

    $button.on('click', function () {
      Api.hideAlert('#course-form-error');
      var code = ($('#new-course-code').val() || '').trim();
      var name = ($('#new-course-name').val() || '').trim();
      var semester = ($('#new-course-semester').val() || '').trim();

      if (!code) { showError('请填写课程代码'); return; }
      if (!CODE_PATTERN.test(code)) {
        showError('课程代码只能包含字母、数字、下划线和短横线，长度 2—30 位');
        return;
      }
      if (!name) { showError('请填写课程名称'); return; }
      if (name.length > 120) { showError('课程名称不能超过 120 个字符'); return; }
      if (!semester) { showError('请选择学期'); return; }

      $button.prop('disabled', true).text('创建中…');
      Api.post('/api/v1/courses/', { code: code.toUpperCase(), name: name, semester: semester })
        .then(function (course) {
          $('#course-modal').modal('hide');
          // Land on the new course so the teacher can add students straight away.
          window.location.href = '/courses/' + course.id + '/';
        })
        .catch(function (err) {
          var details = collectFieldErrors(err.fields);
          showError(err.message + (details.length ? '：' + details.join('；') : ''));
        })
        .always(function () { $button.prop('disabled', false).text('创建课程'); });
    });
  });
})(window, jQuery);
