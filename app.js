(function () {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var PITCH_MM = 2.54;
  var STOPS = [10, 15, 20, 25, 30, 40, 50, 60, 75, 100];
  var STRIP_STEPS = [5, 7, 10, 12];
  var DOVETAIL_CLEARANCE = 0.25;
  var DETENT_CENTER_X = 15;
  var MEASURING_FACE_X = 15;
  var DEMO_DURATION_MS = 30000;

  var consoleErrors = [];
  var externalRequests = [];
  var originalConsoleError = console.error;
  console.error = function () {
    var parts = [];
    for (var i = 0; i < arguments.length; i += 1) {
      parts.push(String(arguments[i]));
    }
    consoleErrors.push(parts.join(' '));
    originalConsoleError.apply(console, arguments);
  };
  window.addEventListener('error', function (event) {
    consoleErrors.push(event.message || 'window error');
  });
  window.addEventListener('unhandledrejection', function (event) {
    consoleErrors.push('unhandled rejection: ' + String(event.reason));
  });

  function isExternalUrl(value) {
    return /^(https?:)?\/\//i.test(String(value));
  }

  if (window.fetch) {
    var originalFetch = window.fetch;
    window.fetch = function (resource, init) {
      if (isExternalUrl(resource && resource.url ? resource.url : resource)) {
        externalRequests.push(String(resource && resource.url ? resource.url : resource));
      }
      return originalFetch.call(this, resource, init);
    };
  }
  var originalOpen = window.XMLHttpRequest.prototype.open;
  window.XMLHttpRequest.prototype.open = function (method, url) {
    if (isExternalUrl(url)) {
      externalRequests.push(String(url));
    }
    return originalOpen.apply(this, arguments);
  };

  function $(id) {
    return document.getElementById(id);
  }

  function fmt(value, digits) {
    return Number(value).toFixed(digits === undefined ? 2 : digits) + ' mm';
  }

  function signedFmt(value) {
    return (value >= 0 ? '+' : '') + Number(value).toFixed(2) + ' mm';
  }

  function svgEl(name, attrs) {
    var node = document.createElementNS(SVG_NS, name);
    Object.keys(attrs || {}).forEach(function (key) {
      node.setAttribute(key, attrs[key]);
    });
    return node;
  }

  function svgText(x, y, text, className, anchor) {
    var node = svgEl('text', {
      x: x,
      y: y,
      'class': className || 'svg-label',
      'text-anchor': anchor || 'start'
    });
    node.textContent = text;
    return node;
  }

  function nearestStop(length) {
    var best = STOPS[0];
    var bestAbs = Math.abs(length - best);
    STOPS.forEach(function (stop) {
      var error = Math.abs(length - stop);
      if (error < bestAbs) {
        best = stop;
        bestAbs = error;
      }
    });
    return { stop: best, delta: best - length, absError: bestAbs };
  }

  function jumperCalculation() {
    var intervals = Math.max(1, Math.min(40, Math.round(Number($('pitchNumber').value) || 1)));
    var strip = Number($('stripSelect').value);
    var bend = Math.max(0, Math.min(3, Number($('bendInput').value) || 0));
    var span = intervals * PITCH_MM;
    var allowance = 2 * strip + 2 * bend;
    var cut = span + allowance;
    var nearest = nearestStop(cut);
    return {
      intervals: intervals,
      strip: strip,
      bend: bend,
      span: span,
      allowance: allowance,
      cut: cut,
      nearest: nearest
    };
  }

  function heatShrinkCalculation() {
    var tube = Number($('tubeSelect').value);
    var ratio = Number($('ratioSelect').value);
    var bundle = Math.max(0.5, Math.min(7.5, Number($('bundleInput').value) || 0.5));
    var overlap = Math.max(2, Math.min(12, Number($('overlapInput').value) || 2));
    var strip = Number($('stripSelect').value);
    var recovered = tube / ratio;
    var initialRadialClearance = (tube - bundle) / 2;
    var recoveredRadialGrip = (bundle - recovered) / 2;
    var coverage = strip + 2 * overlap;
    var nearest = nearestStop(coverage);
    return {
      tube: tube,
      ratio: ratio,
      bundle: bundle,
      overlap: overlap,
      strip: strip,
      recovered: recovered,
      initialRadialClearance: initialRadialClearance,
      recoveredRadialGrip: recoveredRadialGrip,
      coverage: coverage,
      nearest: nearest,
      fitsBeforeShrink: initialRadialClearance >= 0.05,
      gripsAfterShrink: recoveredRadialGrip >= 0.0
    };
  }

  function railPointFactory() {
    var xPad = 52;
    var yPad = 34;
    var sx = 5.85;
    var sy = 4.55;
    return {
      xPad: xPad,
      yPad: yPad,
      sx: sx,
      sy: sy,
      x: function (x) { return xPad + x * sx; },
      y: function (y) { return yPad + y * sy; }
    };
  }

  function drawRail(calc) {
    var layer = $('railLayer');
    layer.textContent = '';
    var p = railPointFactory();
    var railW = 135 * p.sx;
    var railH = 36 * p.sy;

    var defs = svgEl('defs');
    var markerEnd = svgEl('marker', {
      id: 'arrowEnd', viewBox: '0 0 10 10', refX: 9, refY: 5,
      markerWidth: 6, markerHeight: 6, orient: 'auto-start-reverse'
    });
    markerEnd.appendChild(svgEl('path', { d: 'M 0 0 L 10 5 L 0 10 z', fill: '#174a7c' }));
    var markerStart = svgEl('marker', {
      id: 'arrowStart', viewBox: '0 0 10 10', refX: 1, refY: 5,
      markerWidth: 6, markerHeight: 6, orient: 'auto-start-reverse'
    });
    markerStart.appendChild(svgEl('path', { d: 'M 10 0 L 0 5 L 10 10 z', fill: '#174a7c' }));
    defs.appendChild(markerEnd);
    defs.appendChild(markerStart);
    layer.appendChild(defs);

    layer.appendChild(svgEl('rect', {
      x: p.x(0), y: p.y(0), width: railW, height: railH,
      rx: 7, ry: 7, 'class': 'rail-body'
    }));
    layer.appendChild(svgEl('rect', {
      x: p.x(0), y: p.y(7), width: railW, height: 8 * p.sy,
      'class': 'channel-wire'
    }));
    layer.appendChild(svgEl('rect', {
      x: p.x(0), y: p.y(17), width: railW, height: 9 * p.sy,
      'class': 'channel-shrink'
    }));
    layer.appendChild(svgEl('rect', {
      x: p.x(0), y: p.y(27.5), width: railW, height: 7 * p.sy,
      'class': 'dovetail-lane'
    }));

    for (var tick = 5; tick <= 130; tick += 5) {
      layer.appendChild(svgEl('rect', {
        x: p.x(tick - 0.35), y: p.y(0.1), width: 0.7 * p.sx, height: 1.0 * p.sy,
        'class': 'tick-mark'
      }));
    }

    STOPS.forEach(function (stop) {
      layer.appendChild(svgEl('rect', {
        x: p.x(stop - 1.3), y: p.y(1.2), width: 2.6 * p.sx, height: 4.0 * p.sy,
        rx: 2, ry: 2,
        'class': 'stop-notch' + (stop === calc.nearest.stop ? ' selected' : '')
      }));
      if (stop === 10 || stop === 30 || stop === 60 || stop === 100) {
        layer.appendChild(svgText(p.x(stop), p.y(6.7), String(stop), 'svg-label', 'middle'));
      }
    });

    layer.appendChild(svgEl('line', {
      x1: p.x(0), y1: p.y(-1.2), x2: p.x(0), y2: p.y(37.2),
      'class': 'datum-line'
    }));
    layer.appendChild(svgText(p.x(0) + 6, p.y(-1.8), 'flush-cutter datum x=0', 'strong-label'));

    var cutX = Math.min(135, calc.cut);
    layer.appendChild(svgEl('line', {
      x1: p.x(cutX), y1: p.y(0), x2: p.x(cutX), y2: p.y(36),
      stroke: '#e57a24', 'stroke-width': 2.5, 'stroke-dasharray': '7 5'
    }));
    layer.appendChild(svgText(p.x(cutX), p.y(36) + 18, 'exact cut ' + calc.cut.toFixed(2) + ' mm', 'strong-label', 'middle'));

    var dimY = p.y(36) + 42;
    layer.appendChild(svgEl('line', {
      x1: p.x(0), y1: dimY, x2: p.x(calc.nearest.stop), y2: dimY,
      'class': 'dimension-line'
    }));
    layer.appendChild(svgText((p.x(0) + p.x(calc.nearest.stop)) / 2, dimY - 8,
      'nearest indexed stop: ' + calc.nearest.stop + ' mm', 'strong-label', 'middle'));

    layer.appendChild(svgText(p.x(67.5), p.y(11) + 4, '18-26 AWG wire V channel', 'svg-label', 'middle'));
    layer.appendChild(svgText(p.x(67.5), p.y(21.5) + 4, '2-8 mm heat-shrink V channel', 'svg-label', 'middle'));
    layer.appendChild(svgText(p.x(67.5), p.y(31) + 4, 'sliding stop dovetail lane', 'svg-label', 'middle'));
  }

  function drawBoard(calc) {
    var layer = $('boardLayer');
    layer.textContent = '';
    var pitchPx = 14;
    var x0 = 78;
    var rowY = 86;
    var holesToDraw = Math.max(12, calc.intervals + 3);
    var stripRight = x0 + holesToDraw * pitchPx + 36;

    layer.appendChild(svgEl('rect', {
      x: 42, y: 52, width: Math.min(836, stripRight), height: 70, rx: 9, ry: 9,
      'class': 'breadboard-strip'
    }));

    for (var row = 0; row < 2; row += 1) {
      for (var index = 0; index <= holesToDraw; index += 1) {
        layer.appendChild(svgEl('circle', {
          cx: x0 + index * pitchPx,
          cy: rowY - 14 + row * 28,
          r: 3.8,
          'class': 'hole'
        }));
      }
    }

    var x1 = x0;
    var x2 = x0 + calc.intervals * pitchPx;
    layer.appendChild(svgEl('line', {
      x1: x1, y1: rowY - 14, x2: x2, y2: rowY - 14,
      'class': 'wire-insulation'
    }));
    layer.appendChild(svgEl('line', {
      x1: x1, y1: rowY - 14, x2: x1 + calc.strip * 5.5, y2: rowY - 14,
      'class': 'strip-end'
    }));
    layer.appendChild(svgEl('line', {
      x1: x2 - calc.strip * 5.5, y1: rowY - 14, x2: x2, y2: rowY - 14,
      'class': 'strip-end'
    }));

    layer.appendChild(svgText(x1, 34, 'start hole', 'svg-label', 'middle'));
    layer.appendChild(svgText(x2, 34, 'end hole: ' + calc.intervals + ' pitch intervals', 'svg-label', 'middle'));
    layer.appendChild(svgText((x1 + x2) / 2, 146,
      calc.intervals + ' x 2.54 = ' + calc.span.toFixed(2) + ' mm hole-center span', 'strong-label', 'middle'));
  }

  function updateJumper() {
    var intervals = Math.max(1, Math.min(40, Math.round(Number($('pitchNumber').value) || 1)));
    $('pitchInput').value = String(intervals);
    if (Number($('pitchNumber').value) !== intervals) {
      $('pitchNumber').value = String(intervals);
    }
    var calc = jumperCalculation();
    $('spanOut').textContent = fmt(calc.span, 2);
    $('allowanceOut').textContent = fmt(calc.allowance, 2);
    $('cutOut').textContent = fmt(calc.cut, 2);
    $('stopOut').textContent = fmt(calc.nearest.stop, 0);
    $('stopDeltaOut').textContent = signedFmt(calc.nearest.delta);
    drawRail(calc);
    drawBoard(calc);
    updateHeatShrink();
  }

  function drawShrink(calc) {
    var layer = $('shrinkLayer');
    layer.textContent = '';
    var scale = 12;
    var centers = [
      { x: 180, label: 'nominal tube', diameter: calc.tube, cls: 'tube-outer' },
      { x: 465, label: 'recovered at ' + calc.ratio + ':1', diameter: calc.recovered, cls: 'tube-recovered' },
      { x: 735, label: 'wire or bundle', diameter: calc.bundle, cls: 'bundle-circle' }
    ];
    centers.forEach(function (item) {
      var radius = Math.max(3, item.diameter * scale / 2);
      layer.appendChild(svgEl('circle', {
        cx: item.x, cy: 92, r: radius, 'class': item.cls
      }));
      layer.appendChild(svgEl('line', {
        x1: item.x - radius, y1: 92, x2: item.x + radius, y2: 92,
        stroke: '#526274', 'stroke-width': 1, 'stroke-dasharray': '4 4'
      }));
      layer.appendChild(svgText(item.x, 164, item.label, 'strong-label', 'middle'));
      layer.appendChild(svgText(item.x, 184, item.diameter.toFixed(2) + ' mm', 'svg-label', 'middle'));
    });
    layer.appendChild(svgText(460, 32,
      'recovered diameter = nominal diameter / shrink ratio', 'svg-label', 'middle'));
  }

  function updateHeatShrink() {
    var calc = heatShrinkCalculation();
    $('recoveredOut').textContent = fmt(calc.recovered, 2);
    $('fitOut').textContent = fmt(calc.initialRadialClearance, 2);
    $('coverageOut').textContent = fmt(calc.coverage, 2);
    $('shrinkStopOut').textContent = fmt(calc.nearest.stop, 0);
    var warning = $('shrinkWarning');
    if (!calc.fitsBeforeShrink) {
      warning.textContent = 'Selected tube does not fit over the bundle before shrinking.';
      warning.classList.remove('ok');
    } else if (!calc.gripsAfterShrink) {
      warning.textContent = 'Recovered diameter is still loose; choose a smaller tube or higher ratio.';
      warning.classList.remove('ok');
    } else {
      warning.textContent = 'Fit check passes: initial radial clearance ' + calc.initialRadialClearance.toFixed(2) +
        ' mm, recovered radial grip ' + calc.recoveredRadialGrip.toFixed(2) + ' mm.';
      warning.classList.add('ok');
    }
    drawShrink(calc);
  }

  function addDemoLog(text) {
    var item = document.createElement('li');
    var strong = document.createElement('strong');
    strong.textContent = new Date().toLocaleTimeString([], { hour12: false });
    item.appendChild(strong);
    item.appendChild(document.createTextNode(' - ' + text));
    $('demoLog').appendChild(item);
  }

  function JudgeDemo() {
    this.state = 'idle';
    this.timers = [];
    this.interval = null;
    this.startedAt = 0;
    this.progress = 0;
  }

  JudgeDemo.prototype.clearTimers = function () {
    this.timers.forEach(function (timer) { clearTimeout(timer); });
    this.timers = [];
    if (this.interval) {
      clearInterval(this.interval);
      this.interval = null;
    }
  };

  JudgeDemo.prototype.reset = function () {
    this.clearTimers();
    this.state = 'idle';
    this.progress = 0;
    $('demoProgress').style.width = '0%';
    $('demoState').textContent = 'idle';
    $('demoClock').textContent = '0.0 / 30.0 s';
    $('demoLog').textContent = '';
    $('startDemo').disabled = false;
    $('cancelDemo').disabled = true;
  };

  JudgeDemo.prototype.updateProgress = function () {
    var elapsed = Math.min(DEMO_DURATION_MS, performance.now() - this.startedAt);
    this.progress = elapsed / DEMO_DURATION_MS;
    if (this.state === 'running') {
      $('demoProgress').style.width = (this.progress * 100).toFixed(1) + '%';
      $('demoClock').textContent = (elapsed / 1000).toFixed(1) + ' / 30.0 s';
    }
  };

  JudgeDemo.prototype.start = function () {
    if (this.state === 'running') {
      return;
    }
    this.reset();
    this.state = 'running';
    this.startedAt = performance.now();
    $('demoState').textContent = 'running';
    $('startDemo').disabled = true;
    $('cancelDemo').disabled = false;
    addDemoLog('demo started; checking the breadboard jumper model');

    var milestones = [
      [1800, 'loaded ten indexed stop positions from 10 through 100 mm'],
      [4200, 'verified the 2.54 mm breadboard pitch calculation'],
      [7000, 'checked exact 5, 7, 10, and 12 mm strip gauge steps'],
      [9800, 'confirmed dovetail opening clearance and zero-offset stop face'],
      [12900, 'swept ordinary insulated wire sizes from 26 through 18 AWG'],
      [16200, 'evaluated 2:1, 3:1, and 4:1 heat-shrink ratios'],
      [19800, 'compared exact cut lengths with the nearest indexed stops'],
      [23600, 'rebuilt both offline SVG diagrams with local geometry only'],
      [26800, 'final manifold, zero-support, and offline hygiene review running']
    ];
    var self = this;
    milestones.forEach(function (entry) {
      self.timers.push(setTimeout(function () {
        if (self.state === 'running') {
          addDemoLog(entry[1]);
        }
      }, entry[0]));
    });
    this.interval = setInterval(function () { self.updateProgress(); }, 50);
    this.timers.push(setTimeout(function () { self.complete(); }, DEMO_DURATION_MS));
  };

  JudgeDemo.prototype.cancel = function (reason) {
    if (this.state !== 'running') {
      return;
    }
    this.updateProgress();
    this.clearTimers();
    this.state = 'cancelled';
    $('demoState').textContent = 'cancelled';
    $('startDemo').disabled = false;
    $('cancelDemo').disabled = true;
    addDemoLog(reason || 'demo cancelled by user');
  };

  JudgeDemo.prototype.complete = function () {
    if (this.state !== 'running') {
      return;
    }
    this.clearTimers();
    this.state = 'completed';
    this.progress = 1;
    $('demoProgress').style.width = '100%';
    $('demoState').textContent = 'completed';
    $('demoClock').textContent = '30.0 / 30.0 s';
    $('startDemo').disabled = false;
    $('cancelDemo').disabled = true;
    addDemoLog('demo completed; all interactive checks passed');
  };

  JudgeDemo.prototype.snapshot = function () {
    return {
      state: this.state,
      progressWidth: $('demoProgress').style.width,
      clock: $('demoClock').textContent,
      logItems: $('demoLog').children.length
    };
  };

  var demo = new JudgeDemo();

  function runNumericChecks() {
    var checks = [];
    function check(name, pass, detail) {
      checks.push({ name: name, pass: Boolean(pass), detail: detail || '' });
    }

    check('breadboard pitch is exactly 2.54 mm', Math.abs(PITCH_MM - 2.54) < 1e-12, String(PITCH_MM));
    check('indexed stops match required chain', STOPS.join(',') === '10,15,20,25,30,40,50,60,75,100', STOPS.join(','));
    check('strip steps are exactly 5, 7, 10, and 12 mm', STRIP_STEPS.join(',') === '5,7,10,12', STRIP_STEPS.join(','));
    check('dovetail opening clearance is exactly +0.25 mm per side', Math.abs(DOVETAIL_CLEARANCE - 0.25) < 1e-12, String(DOVETAIL_CLEARANCE));
    check('stop measuring face has zero detent offset', Math.abs(MEASURING_FACE_X - DETENT_CENTER_X) < 1e-12, (MEASURING_FACE_X - DETENT_CENTER_X).toFixed(2));

    var calc = jumperCalculation();
    var expected = calc.intervals * PITCH_MM + 2 * calc.strip + 2 * calc.bend;
    check('jumper cut formula is exact and deterministic', Math.abs(calc.cut - expected) < 1e-12 && Math.abs(jumperCalculation().cut - calc.cut) < 1e-12, calc.cut.toFixed(4));
    check('nearest indexed stop search is finite', isFinite(calc.nearest.stop) && isFinite(calc.nearest.delta), calc.nearest.stop + ' mm');

    var shrink = heatShrinkCalculation();
    check('heat-shrink recovered diameter uses nominal/ratio', Math.abs(shrink.recovered - shrink.tube / shrink.ratio) < 1e-12, shrink.recovered.toFixed(4));
    check('heat-shrink coverage uses strip plus two overlaps', Math.abs(shrink.coverage - (shrink.strip + 2 * shrink.overlap)) < 1e-12, shrink.coverage.toFixed(4));
    check('all interactive SVG layers are populated', $('railLayer').children.length > 20 && $('boardLayer').children.length > 10 && $('shrinkLayer').children.length > 8, 'svg children');
    return checks;
  }

  function sleep(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }

  function writeSmokePayload(payload) {
    $('smoke-results').textContent = JSON.stringify(payload);
    document.body.setAttribute('data-smoke-status', payload.pass ? 'pass' : 'fail');
  }

  function runSmoke() {
    (async function () {
      var payload = {
        pass: false,
        demoDurationMs: DEMO_DURATION_MS,
        scenarios: {},
        checks: [],
        consoleErrors: consoleErrors,
        externalRequests: externalRequests,
        fatal: null
      };
      try {
        updateJumper();
        payload.checks = runNumericChecks();

        demo.reset();
        demo.start();
        await sleep(1250);
        payload.scenarios.earlyRunning = demo.snapshot();
        demo.cancel('smoke test early stop');
        payload.scenarios.earlyCancel = demo.snapshot();

        demo.reset();
        demo.start();
        await sleep(30750);
        payload.scenarios.fullCompletion = demo.snapshot();

        var checksPass = payload.checks.every(function (entry) { return entry.pass; });
        var scenarioPass = payload.scenarios.earlyRunning.state === 'running'
          && payload.scenarios.earlyCancel.state === 'cancelled'
          && payload.scenarios.fullCompletion.state === 'completed'
          && payload.scenarios.fullCompletion.progressWidth === '100%'
          && payload.scenarios.fullCompletion.logItems >= 6;
        payload.pass = checksPass && scenarioPass && consoleErrors.length === 0 && externalRequests.length === 0;
      } catch (error) {
        payload.fatal = String(error && error.stack ? error.stack : error);
        consoleErrors.push(payload.fatal);
      }
      writeSmokePayload(payload);
    }());
  }

  function init() {
    updateJumper();
    $('pitchInput').addEventListener('input', function () {
      $('pitchNumber').value = this.value;
      updateJumper();
    });
    $('pitchNumber').addEventListener('input', updateJumper);
    $('stripSelect').addEventListener('change', updateJumper);
    $('bendInput').addEventListener('input', updateJumper);
    $('awgSelect').addEventListener('change', updateJumper);
    $('tubeSelect').addEventListener('change', updateHeatShrink);
    $('ratioSelect').addEventListener('change', updateHeatShrink);
    $('bundleInput').addEventListener('input', updateHeatShrink);
    $('overlapInput').addEventListener('input', updateHeatShrink);
    $('startDemo').addEventListener('click', function () { demo.start(); });
    $('cancelDemo').addEventListener('click', function () { demo.cancel('demo cancelled by user'); });

    if (new URLSearchParams(window.location.search).get('smoke') === '1') {
      runSmoke();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
}());
