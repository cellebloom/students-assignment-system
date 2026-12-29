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

  function setupSemesterWheel(wheel) {
    var options = Array.from(wheel.querySelectorAll('[role="option"]'));
    var minYear = Number(wheel.dataset.minYear);
    var maxYear = Number(wheel.dataset.maxYear);
    var index = options.findIndex(function (option) { return option.getAttribute('aria-selected') === 'true'; });

    function select(next) {
      if (options[index]) options[index].setAttribute('aria-selected', 'false');
      index = Math.max(0, Math.min(options.length - 1, next));
      options[index].setAttribute('aria-selected', 'true');
      wheel.setAttribute('aria-activedescendant', options[index].id);
    }

    function align() {
      wheel.scrollTop = index * options[0].offsetHeight;
    }

    function yearOptions(first, last) {
      var fragment = document.createDocumentFragment();
      for (var year = first; year <= last; year++) {
        var option = document.createElement('div');
        option.className = 'semester-wheel-option';
        option.id = 'semester-year-' + year;
        option.dataset.value = String(year);
        option.textContent = year + ' 年';
        option.setAttribute('role', 'option');
        option.setAttribute('aria-selected', 'false');
        fragment.appendChild(option);
      }
      return fragment;
    }

    function extendYears() {
      if (!maxYear) return;
      var first = Number(options[0].dataset.value);
      var last = Number(options[options.length - 1].dataset.value);
      if (index === 0 && first > minYear) {
        var start = Math.max(minYear, first - 12);
        wheel.prepend(yearOptions(start, first - 1));
        options = Array.from(wheel.querySelectorAll('[role="option"]'));
        index += first - start;
        align();
      } else if (index === options.length - 1 && last < maxYear) {
        wheel.append(yearOptions(last + 1, Math.min(maxYear, last + 12)));
        options = Array.from(wheel.querySelectorAll('[role="option"]'));
      }
    }

    function syncScroll() {
      var optionHeight = options[0].offsetHeight;
      if (!optionHeight) return;
      select(Math.round(wheel.scrollTop / optionHeight));
      extendYears();
    }

    select(index);
    wheel.addEventListener('scroll', syncScroll);
    var wheelDistance = 0;
    var lastWheelTime = 0;
    wheel.addEventListener('wheel', function (event) {
      if (event.ctrlKey || Math.abs(event.deltaX) >= Math.abs(event.deltaY)) return;
      event.preventDefault();
      var direction = Math.sign(event.deltaY);
      if (event.timeStamp - lastWheelTime > 160 || Math.sign(wheelDistance) !== direction) wheelDistance = 0;
      lastWheelTime = event.timeStamp;
      var stepDistance = options[0].offsetHeight;
      wheelDistance += event.deltaMode === 0 ? event.deltaY : direction * stepDistance;
      if (!stepDistance || Math.abs(wheelDistance) < stepDistance) return;
      wheelDistance = 0;
      extendYears();
      select(index + direction);
      align();
    }, { passive: false });
    wheel.addEventListener('click', function (event) {
      var next = options.indexOf(event.target.closest('[role="option"]'));
      if (next < 0) return;
      select(next);
      align();
    });
    wheel.addEventListener('keydown', function (event) {
      var moves = { ArrowUp: index - 1, ArrowDown: index + 1, Home: 0, End: options.length - 1 };
      if (!Object.prototype.hasOwnProperty.call(moves, event.key)) return;
      event.preventDefault();
      select(moves[event.key]);
      align();
    });
    return {
      align: align,
      value: function () {
        syncScroll();
        return options[index].dataset.value;
      }
    };
  }

  $(function () {
    var $button = $('#btn-save-course');
    if (!$button.length) { return; }
    var yearWheel = setupSemesterWheel(document.getElementById('semester-year'));
    var seasonWheel = setupSemesterWheel(document.getElementById('semester-season'));

    $('#btn-new-course').on('click', function () {
      Api.hideAlert('#course-form-error');
      $('#course-modal').modal('show');
    });

    // Clear the error banner as soon as the teacher starts fixing the form.
    $('#course-modal').on('input', 'input', function () {
      Api.hideAlert('#course-form-error');
    });

    $('#course-modal').on('shown.bs.modal', function () {
      yearWheel.align();
      seasonWheel.align();
      $('#new-course-code').trigger('focus');
    });

    $button.on('click', function () {
      Api.hideAlert('#course-form-error');
      var code = ($('#new-course-code').val() || '').trim();
      var name = ($('#new-course-name').val() || '').trim();
      var semester = yearWheel.value() + seasonWheel.value();
      var joinPolicy = $('#new-course-join-policy').val();

      if (!code) { showError('请填写课程代码'); return; }
      if (!CODE_PATTERN.test(code)) {
        showError('课程代码只能包含字母、数字、下划线和短横线，长度 2—30 位');
        return;
      }
      if (!name) { showError('请填写课程名称'); return; }
      if (name.length > 120) { showError('课程名称不能超过 120 个字符'); return; }

      $button.prop('disabled', true).text('创建中…');
      Api.post('/api/v1/courses/', { code: code.toUpperCase(), name: name, semester: semester, join_policy: joinPolicy })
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
