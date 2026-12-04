import type { RunDetail } from './types';

export function assertComparableRuns(left: RunDetail, right: RunDetail): void {
  if (!left.run.suite_fingerprint || left.run.suite_fingerprint !== right.run.suite_fingerprint) {
    throw new Error('These runs do not establish the same frozen suite content. Inspect their exported provenance before comparing results.');
  }
  const leftIds = left.run.selection?.task_ids;
  const rightIds = right.run.selection?.task_ids;
  if (!leftIds?.length || !rightIds?.length) {
    throw new Error('These runs do not record their selected tasks. Inspect their exported provenance before comparing results.');
  }
  if (JSON.stringify([...leftIds].sort()) !== JSON.stringify([...rightIds].sort())) {
    throw new Error('These runs selected different tasks. Choose runs evaluated on the same complete triplets to compare their accuracy.');
  }
  if (!left.run.prompt_version?.trim() || left.run.prompt_version !== right.run.prompt_version) {
    throw new Error('These runs do not establish the same prompt version. Choose runs with matching recorded instructions.');
  }
  if (!left.run.evaluator_source_sha256?.trim() || left.run.evaluator_source_sha256 !== right.run.evaluator_source_sha256) {
    throw new Error('These runs do not establish the same evaluator source. Scores from different scoring implementations cannot form a matched comparison.');
  }
}
