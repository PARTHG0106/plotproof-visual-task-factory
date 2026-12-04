import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import ts from 'typescript';

const testsPath = dirname(fileURLToPath(import.meta.url));
const compiledPath = mkdtempSync(join(testsPath, '.compiled-'));
const require = createRequire(import.meta.url);
let components;
let assertComparableRuns;
try {
  writeFileSync(join(compiledPath, 'package.json'), '{"type":"commonjs"}');
  for (const source of ['App.tsx', 'runEvidence.ts']) {
    const result = ts.transpileModule(readFileSync(join(testsPath, '..', 'src', source), 'utf8'), {
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
    });
    writeFileSync(join(compiledPath, source.replace(/\.tsx?$/, '.js')), result.outputText);
  }
  components = require(join(compiledPath, 'App.js'));
  ({ assertComparableRuns } = require(join(compiledPath, 'runEvidence.js')));
} finally {
  assert.equal(dirname(resolve(compiledPath)), resolve(testsPath));
  rmSync(compiledPath, { recursive: true });
}

const noop = () => {};
const response = { task_id: 'g1-base', group_id: 'g1', variant: 'base', family: 'grouped_bar', operation: 'lookup', difficulty: 'medium', expected_answer: 10, raw_response: '10', parsed_answer: 10, correct: true, status: 'ok' };
const run = { id: 'run-a', suite_id: 'suite', suite_fingerprint: 'frozen-hash', prompt_version: 'prompt-v1', evaluator_source_sha256: 'scorer-hash', provider: 'openai-compatible', model: 'vision-model', status: 'running', selection: { task_count: 3, task_ids: ['g1-base', 'g1-evidence', 'g1-style'] } };
const renderRun = (detail) => renderToStaticMarkup(createElement(components.RunInspector, { detail, onBack: noop, onTask: noop }));

test('partial accuracy keeps missing selected tasks in the denominator', () => {
  const html = renderRun({ run, metrics: null, responses: [response] });
  assert.match(html, /33\.3%/);
  assert.match(html, /1 correct \/ 3 selected tasks · partial/);
  assert.doesNotMatch(html, /100\.0%/);
});

test('accuracy and correct count use one metrics snapshot while responses advance', () => {
  const html = renderRun({ run, metrics: { total_tasks: 3, correct: 0, accuracy: 0 }, responses: [response] });
  assert.match(html, /0\.0%/);
  assert.match(html, /0 correct \/ 3 selected tasks · partial/);
  assert.doesNotMatch(html, /1 correct \/ 3/);
});

test('unknown selected denominator does not produce an accuracy percentage', () => {
  const html = renderRun({ run: { ...run, selection: undefined }, metrics: null, responses: [response] });
  assert.match(html, /Answer accuracy<\/span><strong>—<\/strong>/);
  assert.match(html, /1 correct \/ unconfirmed selected tasks/);
  assert.doesNotMatch(html, /100\.0%/);
});

test('an error response cannot contribute to the accuracy fallback', () => {
  const html = renderRun({ run, metrics: null, responses: [{ ...response, status: 'format_error' }] });
  assert.match(html, /0 correct \/ 3 selected tasks/);
  assert.match(html, /0\.0%/);
});

const task = { id: 'g1-base', group_id: 'g1', seed: 42, split: 'test', variant: 'base', family: 'grouped_bar', operation: 'lookup', difficulty: 'medium', question: 'What is the value?', answer: 10, answer_type: 'number', chart: { categories: ['A'], series: ['S'], values: [[10]], title: 'Chart', unit: 'units' } };
const renderSuite = (accepted) => renderToStaticMarkup(createElement(components.SuiteInspector, { suite: { manifest: { id: 'suite', seed: 42, group_count: 1, task_count: 3 }, tasks: ['base', 'evidence', 'style'].map(variant => ({ ...task, id: `g1-${variant}`, variant, validation: accepted === undefined ? undefined : { accepted } })) }, onBack: noop, onEvaluate: noop }));

test('suite badge requires every task to have confirmed acceptance', () => {
  assert.match(renderSuite(true), />Validated<\/span>/);
  assert.match(renderSuite(false), /Validation not confirmed/);
  assert.match(renderSuite(undefined), /Validation not confirmed/);
});

test('comparison accepts only the same recorded selected tasks and frozen content', () => {
  const left = { run, metrics: null, responses: [response] };
  const right = { run: { ...run, id: 'run-b', selection: { ...run.selection, task_ids: [...run.selection.task_ids].reverse() } }, metrics: null, responses: [] };
  assert.doesNotThrow(() => assertComparableRuns(left, right));
  assert.throws(() => assertComparableRuns(left, { ...right, run: { ...right.run, suite_fingerprint: 'different' } }), /same frozen suite content/);
  assert.throws(() => assertComparableRuns(left, { ...right, run: { ...right.run, selection: { task_ids: ['g2-base', 'g2-evidence', 'g2-style'] } } }), /different tasks/);
  assert.throws(() => assertComparableRuns(left, { ...right, run: { ...right.run, selection: undefined }, responses: [response] }), /do not record their selected tasks/);
});


test('comparison rejects different or missing prompts and scorer provenance', () => {
  const left = { run, metrics: null, responses: [] };
  for (const prompt_version of ['different', undefined, '']) {
    assert.throws(() => assertComparableRuns(left, { ...left, run: { ...run, prompt_version } }), /same prompt version/);
  }
  for (const evaluator_source_sha256 of ['different', undefined, '']) {
    assert.throws(() => assertComparableRuns(left, { ...left, run: { ...run, evaluator_source_sha256 } }), /same evaluator source/);
  }
});
