// procedure-report.js
// "Report" / "Wrong?" buttons: the pilot says a procedure popped up wrongly or
// did not pop up. The server stores what every show rule saw at this moment.
(function () {
    'use strict';

    var LABEL_RESET_MS = 4000;

    document.addEventListener('click', function (e) {
        var btn = e.target.closest ? e.target.closest('[data-report-procedure]') : null;
        if (!btn || btn.disabled) return;

        var label = btn.textContent;
        function done(text) {
            btn.textContent = text;
            setTimeout(function () {
                btn.textContent = label;
                btn.disabled = false;
            }, LABEL_RESET_MS);
        }

        btn.disabled = true;
        fetch(SimFlow.config().urls.reportProcedure, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': SimFlow.csrfToken(),
            },
            body: JSON.stringify({
                page: btn.getAttribute('data-report-procedure'),
                suggested: btn.getAttribute('data-report-suggested') || '',
            }),
        }).then(function (res) {
            if (res.ok) done('Reported');
            else done(res.status === 422 ? 'No sim data' : 'Failed');
        }).catch(function () {
            done('Failed');
        });
    });
}());
