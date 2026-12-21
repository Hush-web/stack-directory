/* Stack. — progressive enhancements for the directory and detail pages. */
(function () {
  'use strict';

  function refreshIcons() {
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      window.lucide.createIcons();
    }
  }

  function setupDirectoryControls() {
    var controls = document.getElementById('directory-controls');
    var searchInput = document.getElementById('api-search');
    if (!controls || !searchInput) return;

    var clearSearch = document.getElementById('search-clear');
    var shortcutHint = document.getElementById('search-shortcut');

    function syncSearchChrome() {
      var hasValue = searchInput.value.length > 0;
      if (clearSearch) {
        clearSearch.classList.toggle('hidden', !hasValue);
        clearSearch.classList.toggle('inline-flex', hasValue);
      }
      if (shortcutHint) {
        // `hidden` would lose to the responsive `sm:inline-flex` utility on the
        // hint, so use visibility instead.
        shortcutHint.classList.toggle('invisible', hasValue);
      }
    }

    function requestResults() {
      if (window.htmx && typeof window.htmx.trigger === 'function') {
        window.htmx.trigger(searchInput, 'search');
      }
    }

    syncSearchChrome();
    searchInput.addEventListener('input', syncSearchChrome);
    searchInput.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && searchInput.value.length > 0) {
        event.preventDefault();
        searchInput.value = '';
        syncSearchChrome();
        requestResults();
      }
    });

    if (clearSearch) {
      clearSearch.addEventListener('click', function () {
        searchInput.value = '';
        syncSearchChrome();
        searchInput.focus();
        requestResults();
      });
    }

    // The form is a no-JS fallback; with HTMX loaded, Enter should not reload.
    controls.addEventListener('submit', function (event) {
      event.preventDefault();
    });

    // The empty state is swapped in by HTMX, so delegate its reset button.
    document.addEventListener('click', function (event) {
      var target = event.target;
      if (!(target instanceof Element)) return;
      if (!target.closest('[data-clear-filters]')) return;

      searchInput.value = '';
      syncSearchChrome();

      var allCategory = controls.querySelector('input[name="category"][value="All"]');
      if (allCategory) allCategory.checked = true;

      var noCcToggle = document.getElementById('no-cc-toggle');
      if (noCcToggle) noCcToggle.checked = false;

      searchInput.focus();
      requestResults();
    });
  }

  function setupSearchShortcut() {
    document.addEventListener('keydown', function (event) {
      if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey) return;

      var target = event.target;
      if (target instanceof HTMLElement) {
        if (target.isContentEditable) return;
        var tag = target.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      }

      var inputs = Array.prototype.slice.call(document.querySelectorAll('[data-search-input]'));
      var visibleInput = inputs.find(function (input) {
        return input.offsetParent !== null;
      });
      if (!visibleInput) return;

      event.preventDefault();
      visibleInput.focus();
      if (typeof visibleInput.select === 'function') visibleInput.select();
    });
  }

  function setupMobileMenu() {
    var button = document.getElementById('mobile-menu-button');
    var menu = document.getElementById('mobile-menu');
    if (!button || !menu) return;

    function setIcon(name) {
      button.innerHTML = '<i data-lucide="' + name + '" class="h-[18px] w-[18px]" aria-hidden="true"></i>';
      refreshIcons();
    }

    function setOpen(open) {
      menu.classList.toggle('hidden', !open);
      button.setAttribute('aria-expanded', String(open));
      button.setAttribute('aria-label', open ? 'Close navigation menu' : 'Open navigation menu');
      setIcon(open ? 'x' : 'menu');
    }

    button.addEventListener('click', function (event) {
      // The icon node is replaced inside setOpen(), so stop this click from
      // reaching the outside-click handler below (where the detached node no
      // longer counts as being inside the button).
      event.stopPropagation();
      setOpen(menu.classList.contains('hidden'));
    });

    menu.querySelectorAll('a').forEach(function (link) {
      link.addEventListener('click', function () {
        setOpen(false);
      });
    });

    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !menu.classList.contains('hidden')) {
        setOpen(false);
        button.focus();
      }
    });

    document.addEventListener('click', function (event) {
      if (menu.classList.contains('hidden')) return;
      var path = typeof event.composedPath === 'function' ? event.composedPath() : [];
      if (path.indexOf(menu) !== -1 || path.indexOf(button) !== -1) return;
      if (menu.contains(event.target) || button.contains(event.target)) return;
      setOpen(false);
    });

    window.addEventListener('resize', function () {
      if (window.matchMedia('(min-width: 1024px)').matches && !menu.classList.contains('hidden')) {
        setOpen(false);
      }
    });
  }

  function setupRowNavigation() {
    document.addEventListener('click', function (event) {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

      var target = event.target;
      if (!(target instanceof Element)) return;

      var row = target.closest('tr[data-href]');
      if (!row) return;

      // Real controls inside the row keep their own behaviour.
      if (target.closest('a, button, input, label, select, textarea')) return;

      // Do not hijack a click that was finishing a text selection.
      var selection = window.getSelection();
      if (selection && selection.toString().trim() !== '') return;

      window.location.assign(row.dataset.href);
    });
  }

  function setupCharCounters() {
    // Small live counters next to community textareas (Reality Checks, replies,
    // discussions, Connect intros). Server-rendered values already show the
    // initial count; this keeps them in sync as the visitor types.
    document.addEventListener('input', function (event) {
      var target = event.target;
      if (!(target instanceof HTMLElement) || !target.id) return;
      var counter = document.querySelector('[data-char-count-for="' + target.id + '"]');
      if (!counter) return;
      var max = target.getAttribute('maxlength');
      counter.textContent = max ? target.value.length + '/' + max : String(target.value.length);
    });
  }

  function focusFirstInvalid(container) {
    var invalid = container.querySelector('[aria-invalid="true"]');
    if (invalid) {
      invalid.focus({ preventScroll: true });
      return true;
    }
    return false;
  }

  function setupHtmxHooks() {
    // Server-side form errors and missing-tool responses are HTML partials.
    // Let HTMX swap them so visitors see an inline message instead of silence.
    document.addEventListener('htmx:beforeSwap', function (event) {
      var detail = event.detail;
      if (!detail || !detail.xhr) return;

      var swapTarget = detail.target || (detail.elt && detail.elt.closest && detail.elt.closest('#alert-form-wrap'));
      var isAlertTarget = Boolean(
        swapTarget &&
        (swapTarget.id === 'alert-form-wrap' ||
          (swapTarget.closest && swapTarget.closest('#alert-form-wrap')))
      );

      if (detail.xhr.status === 422 || (detail.xhr.status === 404 && isAlertTarget)) {
        detail.shouldSwap = true;
        detail.isError = false;
      }
    });

    document.addEventListener('htmx:afterSwap', function (event) {
      refreshIcons();

      var target = event.detail && event.detail.target;
      if (!target) return;

      if (target.id === 'submit-panel') {
        // Thank-you state: move focus to the new heading (and bring it into
        // view). Validation errors: focus the first field that needs fixing.
        var success = target.querySelector('[data-success-focus]');
        if (success) {
          success.focus({ preventScroll: true });
          success.scrollIntoView({ block: 'start', behavior: 'smooth' });
          return;
        }
        var firstInvalid = target.querySelector('[aria-invalid="true"]');
        if (firstInvalid) {
          firstInvalid.focus({ preventScroll: true });
          firstInvalid.scrollIntoView({ block: 'center', behavior: 'smooth' });
        }
        return;
      }

      if (target.id === 'reality-check-form-wrap') {
        // Validation error: focus the first field to fix. Success: the fresh
        // form is back, so put the cursor in the name field without scrolling.
        if (!focusFirstInvalid(target)) {
          var checkName = target.querySelector('#rc-name');
          if (checkName) checkName.focus({ preventScroll: true });
        }
        return;
      }

      if (target.id === 'reply-form-wrap') {
        if (!focusFirstInvalid(target)) {
          var replyName = target.querySelector('#reply-name');
          if (replyName) replyName.focus({ preventScroll: true });
        }
        return;
      }

      if (target.id !== 'alert-form-wrap') return;

      var emailInput = target.querySelector('#alert-email');
      var confirmation = target.querySelector('[role="status"]');
      if (emailInput) {
        emailInput.focus();
      } else if (confirmation) {
        confirmation.setAttribute('tabindex', '-1');
        confirmation.focus({ preventScroll: true });
      }
    });
  }

  function init() {
    refreshIcons();
    setupDirectoryControls();
    setupSearchShortcut();
    setupMobileMenu();
    setupRowNavigation();
    setupCharCounters();
    setupHtmxHooks();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
