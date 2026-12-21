/* Stack. — progressive enhancements for the directory and detail pages. */
(function () {
  'use strict';

  function refreshIcons() {
    if (window.lucide && typeof window.lucide.createIcons === 'function') {
      window.lucide.createIcons();
    }
  }

  /* Keep the "All" feed tab highlighted only when no other filter is active. */
  function syncFeedTabs() {
    var controls = document.getElementById('directory-controls');
    if (!controls) return;
    var anyChecked = Array.prototype.some.call(
      controls.querySelectorAll('input[type="checkbox"]'),
      function (box) { return box.checked; }
    );
    var categorySelect = controls.querySelector('#category-select');
    var categoryIsAll = !categorySelect || categorySelect.value === 'All';
    var allButton = controls.querySelector('[data-filter-reset]');
    if (allButton) {
      var isAll = !anyChecked && categoryIsAll;
      allButton.setAttribute('data-active', isAll ? 'true' : 'false');
      allButton.setAttribute('aria-pressed', isAll ? 'true' : 'false');
    }
  }

  function setupDirectoryControls() {
    var controls = document.getElementById('directory-controls');
    if (!controls) return;

    // The header carries a desktop and a mobile search input; both drive the
    // same live feed and share a value so either one can be submitted.
    var searchInputs = Array.prototype.slice.call(document.querySelectorAll('[data-live-search]'));
    var primarySearch = document.getElementById('api-search') || searchInputs[0] || null;

    function syncSearchChrome() {
      searchInputs.forEach(function (input) {
        var wrap = input.closest('[data-search-wrap]');
        var clear = wrap ? wrap.querySelector('[data-search-clear]') : null;
        var hasValue = input.value.length > 0;
        if (clear) {
          clear.classList.toggle('hidden', !hasValue);
          clear.classList.toggle('inline-flex', hasValue);
        }
      });
    }

    function setSearchValue(value) {
      searchInputs.forEach(function (input) { input.value = value; });
      syncSearchChrome();
    }

    function requestResults() {
      if (window.htmx && typeof window.htmx.trigger === 'function' && primarySearch) {
        window.htmx.trigger(primarySearch, 'search');
      }
    }

    function resetFilters() {
      controls.querySelectorAll('input[type="checkbox"]').forEach(function (box) {
        box.checked = false;
      });
      var categorySelect = controls.querySelector('#category-select');
      if (categorySelect) categorySelect.value = 'All';
      setSearchValue('');
      syncFeedTabs();
    }

    syncSearchChrome();
    syncFeedTabs();

    searchInputs.forEach(function (input) {
      input.addEventListener('input', function () {
        searchInputs.forEach(function (other) {
          if (other !== input && other.value !== input.value) other.value = input.value;
        });
        syncSearchChrome();
      });
      input.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && input.value.length > 0) {
          event.preventDefault();
          setSearchValue('');
          requestResults();
        }
      });
      var wrap = input.closest('[data-search-wrap]');
      var clear = wrap ? wrap.querySelector('[data-search-clear]') : null;
      if (clear) {
        clear.addEventListener('click', function () {
          setSearchValue('');
          input.focus();
          requestResults();
        });
      }
    });

    // The form is a no-JS fallback; with HTMX loaded, Enter should not reload.
    controls.addEventListener('submit', function (event) {
      event.preventDefault();
    });

    controls.addEventListener('change', syncFeedTabs);

    // "All" tab resets every feed filter and the search box in one go.
    controls.addEventListener('click', function (event) {
      var target = event.target instanceof Element ? event.target : null;
      if (!target || !target.closest('[data-filter-reset]')) return;
      resetFilters();
      if (primarySearch) primarySearch.focus();
      requestResults();
    });

    // The empty state is swapped in by HTMX, so delegate its reset button.
    document.addEventListener('click', function (event) {
      var target = event.target instanceof Element ? event.target : null;
      if (!target || !target.closest('[data-clear-filters]')) return;
      resetFilters();
      if (primarySearch) primarySearch.focus();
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

    // The desktop nav appears at Tailwind's `xl` breakpoint (1280px).
    window.addEventListener('resize', function () {
      if (window.matchMedia('(min-width: 1280px)').matches && !menu.classList.contains('hidden')) {
        setOpen(false);
      }
    });
  }

  function setupUtilityBanner() {
    var banner = document.querySelector('[data-utility-banner]');
    if (!banner) return;

    var storageKey = 'stack-utility-banner';
    try {
      if (window.sessionStorage.getItem(storageKey) === 'dismissed') {
        banner.hidden = true;
        return;
      }
    } catch (error) {
      /* sessionStorage can be unavailable in hardened browsers. */
    }

    document.addEventListener('click', function (event) {
      var target = event.target instanceof Element ? event.target : null;
      if (!target || !target.closest('[data-dismiss-banner]')) return;
      banner.hidden = true;
      try {
        window.sessionStorage.setItem(storageKey, 'dismissed');
      } catch (error) {
        /* Dismissal still works for this page view. */
      }
    });
  }

  function setupRowNavigation() {
    document.addEventListener('click', function (event) {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

      var target = event.target;
      if (!(target instanceof Element)) return;

      var row = target.closest('[data-href]');
      if (!row) return;

      // Real controls inside the row keep their own behaviour.
      if (target.closest('a, button, input, label, select, textarea')) return;

      // Do not hijack a click that was finishing a text selection.
      var selection = window.getSelection();
      if (selection && selection.toString().trim() !== '') return;

      window.location.assign(row.dataset.href);
    });
  }

  function setupLightbox() {
    var overlay = null;
    var lastTrigger = null;
    var groupTriggers = [];
    var currentIndex = -1;

    function buildOverlay() {
      overlay = document.createElement('div');
      overlay.className = 'lightbox';
      overlay.hidden = true;
      overlay.setAttribute('role', 'dialog');
      overlay.setAttribute('aria-modal', 'true');
      overlay.setAttribute('aria-label', 'Screenshot viewer');
      overlay.innerHTML =
        '<div class="lightbox-figure">' +
          '<div class="lightbox-bar">' +
            '<span class="lightbox-caption" data-lightbox-caption></span>' +
            '<span class="lightbox-actions">' +
              '<button type="button" class="lightbox-btn" data-lightbox-prev aria-label="Previous screenshot">' +
                '<i data-lucide="chevron-left" class="h-4 w-4" aria-hidden="true"></i>' +
              '</button>' +
              '<button type="button" class="lightbox-btn" data-lightbox-next aria-label="Next screenshot">' +
                '<i data-lucide="chevron-right" class="h-4 w-4" aria-hidden="true"></i>' +
              '</button>' +
              '<button type="button" class="lightbox-btn" data-lightbox-close aria-label="Close screenshot viewer">' +
                '<i data-lucide="x" class="h-4 w-4" aria-hidden="true"></i>' +
              '</button>' +
            '</span>' +
          '</div>' +
          '<img class="lightbox-img" data-lightbox-image alt="">' +
        '</div>';
      document.body.appendChild(overlay);
      refreshIcons();

      overlay.addEventListener('click', function (event) {
        var target = event.target instanceof Element ? event.target : null;
        if (!target) return;
        if (target === overlay) {
          close();
          return;
        }
        if (target.closest('[data-lightbox-close]')) {
          close();
          return;
        }
        if (target.closest('[data-lightbox-prev]')) {
          step(-1);
          return;
        }
        if (target.closest('[data-lightbox-next]')) {
          step(1);
        }
      });
    }

    function render() {
      var trigger = groupTriggers[currentIndex];
      if (!overlay || !trigger) return;
      var image = overlay.querySelector('[data-lightbox-image]');
      var caption = overlay.querySelector('[data-lightbox-caption]');
      var alt = trigger.getAttribute('data-lightbox-alt') || 'Screenshot';
      image.src = trigger.getAttribute('data-lightbox-src') || '';
      image.alt = alt;
      var hasMany = groupTriggers.length > 1;
      caption.textContent = (hasMany ? (currentIndex + 1) + ' / ' + groupTriggers.length + ' \u00b7 ' : '') + alt;
      var prev = overlay.querySelector('[data-lightbox-prev]');
      var next = overlay.querySelector('[data-lightbox-next]');
      if (prev) prev.hidden = !hasMany;
      if (next) next.hidden = !hasMany;
    }

    function open(trigger) {
      if (!overlay) buildOverlay();
      lastTrigger = trigger;
      var group = trigger.getAttribute('data-lightbox-group') || '';
      groupTriggers = Array.prototype.slice.call(document.querySelectorAll('[data-lightbox]')).filter(function (item) {
        if (group) return item.getAttribute('data-lightbox-group') === group;
        return item === trigger;
      });
      if (groupTriggers.indexOf(trigger) === -1) groupTriggers = [trigger];
      currentIndex = groupTriggers.indexOf(trigger);
      overlay.hidden = false;
      document.body.style.overflow = 'hidden';
      render();
      var closeButton = overlay.querySelector('[data-lightbox-close]');
      if (closeButton) closeButton.focus({ preventScroll: true });
    }

    function close() {
      if (!overlay || overlay.hidden) return;
      overlay.hidden = true;
      document.body.style.overflow = '';
      if (lastTrigger && document.contains(lastTrigger)) {
        lastTrigger.focus({ preventScroll: true });
      }
    }

    function step(delta) {
      if (groupTriggers.length < 2) return;
      currentIndex = (currentIndex + delta + groupTriggers.length) % groupTriggers.length;
      render();
    }

    document.addEventListener('click', function (event) {
      var target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      var trigger = target.closest('[data-lightbox]');
      if (!trigger) return;
      event.preventDefault();
      open(trigger);
    });

    document.addEventListener('keydown', function (event) {
      if (!overlay || overlay.hidden) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        step(-1);
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        step(1);
      }
    });
  }

  function setupCopyButtons() {
    function legacyCopy(value) {
      try {
        var field = document.createElement('textarea');
        field.value = value;
        field.setAttribute('readonly', '');
        field.style.position = 'fixed';
        field.style.top = '0';
        field.style.left = '-9999px';
        field.style.opacity = '0';
        document.body.appendChild(field);
        field.select();
        var copied = document.execCommand('copy');
        document.body.removeChild(field);
        return copied;
      } catch (error) {
        return false;
      }
    }

    document.addEventListener('click', function (event) {
      var target = event.target instanceof Element ? event.target : null;
      if (!target) return;
      var button = target.closest('[data-copy-code]');
      if (!button) return;
      event.preventDefault();

      var value = button.getAttribute('data-copy-value') || '';
      if (!value) return;
      var label = button.querySelector('[data-copy-label]');
      var original = label ? label.textContent : 'Copy';
      var resetTimer = null;

      function finish(ok) {
        if (label) label.textContent = ok ? 'Copied' : 'Press Ctrl+C';
        button.classList.toggle('is-copied', ok);
        if (resetTimer) window.clearTimeout(resetTimer);
        resetTimer = window.setTimeout(function () {
          if (label) label.textContent = original;
          button.classList.remove('is-copied');
        }, 1800);
      }

      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(value).then(
          function () { finish(true); },
          function () { finish(legacyCopy(value)); }
        );
      } else {
        finish(legacyCopy(value));
      }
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
      syncFeedTabs();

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

      if (target.id === 'pass-gate-wrap') {
        // Unlocked: announce and focus the revealed code panel. Error: focus
        // the email field (or the first invalid control).
        var unlocked = target.querySelector('[data-pass-unlocked]');
        if (unlocked) {
          unlocked.focus({ preventScroll: true });
        } else if (!focusFirstInvalid(target)) {
          var passEmail = target.querySelector('#pass-email');
          if (passEmail) passEmail.focus({ preventScroll: true });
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
    setupUtilityBanner();
    setupRowNavigation();
    setupLightbox();
    setupCopyButtons();
    setupCharCounters();
    setupHtmxHooks();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
