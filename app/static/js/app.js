document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('form[method="post"], form[method="POST"], form:not([method])').forEach(function (form) {
        if (!form.querySelector('input[name="csrf_token"]')) {
            var field = document.createElement('input');
            field.type = 'hidden';
            field.name = 'csrf_token';
            field.value = window.CSRF_TOKEN;
            form.appendChild(field);
        }
    });

    document.querySelectorAll('[data-confirm]').forEach(function (element) {
        element.addEventListener('click', function (event) {
            if (!window.confirm(element.dataset.confirm)) {
                event.preventDefault();
            }
        });
    });
});

var originalFetch = window.fetch;
window.fetch = function (resource, options) {
    options = options || {};
    var method = (options.method || 'GET').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS') {
        options.headers = new Headers(options.headers || {});
        if (!options.headers.has('X-CSRFToken')) {
            options.headers.set('X-CSRFToken', window.CSRF_TOKEN);
        }
    }
    return originalFetch(resource, options);
};
