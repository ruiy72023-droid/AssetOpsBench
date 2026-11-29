"""Version-bound source capabilities and request-specific delivery receipts.

Preparing a tool result is not delivering it. Only a successful model request
containing the exact registered object records delivery to that recipient.
"""
from __future__ import annotations

import copy
import json
import uuid

from industrial_agent.state.store import Conflict, digest
from .contracts import ToolContractError, original_json, segment


class SourceDelivery:
    def current_source_records(self):
        latest = {}
        records = self.rt.state()['evidence'].values()
        for record in sorted(records, key=lambda item: item['retrieved_at'], reverse=True):
            latest.setdefault((record['source_tool'], record['source_id']), record)
        return list(latest.values())

    def current_source_references(self):
        identities = {(record['id'], record['content_hash'], record['source_version'])
                      for record in self.current_source_records()}
        return [token for token, row in self.get_meta('source_references', {}).items()
                if tuple(row['identity']) in identities]

    def _latest_source_record(self, saved):
        return next((record for record in self.current_source_records()
                     if record['source_tool'] == saved['source_tool'] and record['source_id'] == saved['source_id']), None)

    def _superseded_reference(self, received, saved, current, *, argument='source_ref'):
        replacement = self.source_reference(current['id'], origin='superseded_reference_feedback')
        return ToolContractError('STALE_SOURCE_REFERENCE',
            'This source reference was superseded. Read the current source using the supplied read_reference.',
            argument=argument, received=received, previous_source_version=saved['source_version'],
            current_source_version=current['source_version'], read_reference=replacement)

    def reference_error(self, received, *, argument='source_ref', message=None):
        refs = self.get_meta('source_references', {})
        entry = refs.get(received) if isinstance(received, str) else None
        if entry:
            saved = self._snapshot(entry['identity'])
            current = self._latest_source_record(saved)
            if current and (current['content_hash'], current['source_version']) != tuple(entry['identity'][1:]):
                return self._superseded_reference(received, saved, current, argument=argument)
        return ToolContractError('INVALID_SOURCE_REFERENCE', message or 'Use a current source_ref from the source catalogue.',
                                 **self.reference_feedback(received, argument=argument))

    def _snapshot(self, identity, evidence=None):
        from industrial_agent.state.evidence_content import source_content
        if evidence is not None:
            body = source_content(evidence['content']) if evidence['source_tool'] == 'search_fault_docs' else evidence['content']
            if digest(body) != evidence['content_hash']:
                raise Conflict('current source index content hash mismatch')
        key = digest(identity)
        row = self.meta.execute('SELECT record_json,record_hash FROM source_snapshots WHERE identity=?', (key,)).fetchone()
        if row is None:
            if evidence is None:
                raise Conflict('published immutable source snapshot is missing')
            with self.meta:
                self.meta.execute('INSERT INTO source_snapshots VALUES (?,?,?)',
                    (key, original_json(evidence), digest(evidence)))
            row = (original_json(evidence), digest(evidence))
        try:
            record = json.loads(row[0])
        except (ValueError, TypeError) as error:
            raise Conflict('immutable source snapshot contains invalid JSON') from error
        if not isinstance(record, dict) or digest(record) != row[1] or [record.get('id'), record.get('content_hash'), record.get('source_version')] != identity:
            raise Conflict('immutable source snapshot integrity failure')
        content = source_content(record['content']) if record['source_tool'] == 'search_fault_docs' else record['content']
        if digest(content) != record['content_hash']:
            raise Conflict('immutable source content hash mismatch')
        return copy.deepcopy(record)

    def reference_feedback(self, received, *, argument='source_ref'):
        records = self.current_source_records()
        matching = next((e for e in records if e['id'] == received), None)
        choices = [{'evidence_id': e['id'], 'read_reference': self.source_reference(e['id'], origin='reference_error_catalog')}
                   for e in records[:16]]
        report_ref = received if isinstance(received, str) and received in self.get_meta('accepted_reports', {}) else None
        return {'argument': argument, 'received': received, 'expected_kind': 'read_reference.source_ref (src_...)',
                'read_reference': self.source_reference(matching['id'], origin='reference_error_current') if matching else None,
                'read_references': choices,
                'historical_report_transfer': {'report_refs': [report_ref]} if report_ref else None,
                'catalog_read': {'kind': 'evidence_catalog', 'cursor': 0, 'limit': 16},
                'delegation_without_transfer': {'goal': 'Describe the business goal; omit source_refs and report_refs.'}}

    def source_reference(self, evidence_id, *, origin):
        e = self.rt.state()['evidence'][evidence_id]
        refs = self.get_meta('source_references', {})
        identity = [evidence_id, e['content_hash'], e['source_version']]
        snapshot = self._snapshot(identity, e)
        token = next((key for key, row in refs.items() if row['identity'] == identity), None)
        if token is None:
            token = 'src_' + uuid.uuid4().hex
            refs[token] = {'identity': identity}
            self.put_meta('source_references', refs)
            self.audit('source_reference_published', source_ref=token, evidence_id=evidence_id,
                       evidence_hash=e['content_hash'], source_version=e['source_version'],
                       snapshot_key=digest(identity), snapshot_hash=digest(snapshot),
                       origin=origin, source_read=False)
        self.advertised_sources.setdefault(evidence_id, set()).add((e['content_hash'], e['source_version']))
        return {'source_ref': token}

    def validate_read_reference(self, arguments):
        args = dict(arguments)
        if args.get('source_ref'):
            token = args.pop('source_ref')
            ref = self.get_meta('source_references', {}).get(token)
            if ref is None:
                raise ToolContractError('INVALID_SOURCE_REFERENCE', 'Unknown task-scoped source reference.',
                                        **self.reference_feedback(arguments.get('source_ref')))
            eid, expected_hash, version = ref['identity']
            if args.get('evidence_id', eid) != eid:
                raise ToolContractError('INVALID_SOURCE_REFERENCE', 'Source reference and evidence ID disagree.',
                                        **self.reference_feedback(arguments.get('source_ref')))
            args.update(evidence_id=eid, expected_content_hash=expected_hash, expected_source_version=version)
            saved = self._snapshot(ref['identity'])
            latest = self._latest_source_record(saved)
            if latest and (latest['content_hash'], latest['source_version']) != (expected_hash, version):
                raise self._superseded_reference(token, saved, latest)
        else:
            if 'expected_evidence_hash' in args:
                args['expected_content_hash'] = args.pop('expected_evidence_hash')
            # Keep legacy callers explicit. New agents receive only source_ref.
            eid = args.get('evidence_id')
        e = self.rt.state()['evidence'].get(eid)
        if e is None:
            raise ToolContractError('UNKNOWN_EVIDENCE', 'Unknown evidence ID.')
        from industrial_agent.state.evidence_content import source_content
        body = source_content(e['content']) if e['source_tool'] == 'search_fault_docs' else e['content']
        if digest(body) != e['content_hash']:
            raise Conflict('current source index content hash mismatch')
        current = (e['content_hash'], e['source_version'])
        requested = (args.get('expected_content_hash'), args.get('expected_source_version'))
        matches = lambda pair: all(value is None or value == actual for value, actual in zip(requested, pair))
        if not matches(current):
            refs = self.get_meta('source_references', {}).values()
            previous = next((row['identity'] for row in refs
                             if row['identity'][0] == eid and matches(row['identity'][1:])), None)
            if previous:
                raise self._superseded_reference(eid, self._snapshot(previous), e, argument='evidence_id')
            raise ToolContractError('INVALID_SOURCE_REFERENCE', 'The supplied guard was not published for this evidence; no source read.',
                                    read_reference=self.source_reference(eid, origin='rejected_read_feedback_metadata'))
        return args

    def read_source(self, arguments):
        args = self.validate_read_reference(arguments)
        ref = self.get_meta('source_references', {}).get(arguments.get('source_ref'))
        return self._snapshot(ref['identity']) if ref else copy.deepcopy(self.rt.state()['evidence'][args['evidence_id']])

    def advertise_expert_context(self, snapshot):
        # Directories publish identities, never a claim that originals were read.
        for item in snapshot.get('evidence_registry', []):
            item['read_reference'] = self.source_reference(item['evidence_id'], origin='expert_initial_context_metadata')

    def prepare_delivery(self, value, kind, **identity):
        value = copy.deepcopy(value)
        value['delivery_ref'] = 'delivery_' + uuid.uuid4().hex
        candidates = self.get_meta('delivery_candidates', {})
        candidates[digest(value)] = {'kind': kind, **identity}
        self.put_meta('delivery_candidates', candidates)
        return value

    def source_value(self, evidence):
        value = copy.deepcopy(evidence)
        value['evidence_hash'] = value.pop('content_hash')
        value['source_content_hash'] = value['content'].get('content_hash') if isinstance(value['content'], dict) else None
        value['read_reference'] = self.source_reference(evidence['id'], origin='complete_source_prepared')
        return self.prepare_delivery(value, 'original', evidence_id=evidence['id'],
                                     evidence_hash=evidence['content_hash'], source_version=evidence['source_version'])

    def record_model_delivery(self, role, call_id, messages):
        candidates = self.get_meta('delivery_candidates', {})
        found = {}

        def visit(value):
            if isinstance(value, dict):
                if value.get('delivery_ref'):
                    key = digest(value)
                    if key in candidates:
                        found[key] = candidates[key]
                # A source's raw text is never parsed as an instruction or receipt.
                for item in value.values():
                    if isinstance(item, (dict, list)):
                        visit(item)
            elif isinstance(value, list):
                for item in value:
                    visit(item)

        for message in messages:
            if message['role'] in {'user', 'tool'} and isinstance(message.get('content'), str):
                try:
                    visit(json.loads(message['content']))
                except ValueError:
                    pass
        for info in found.values():
            self.audit('model_content_delivered', model_request_id=call_id, recipient_role=role,
                       delegation_id=self.get_meta('active_delegation') if role != 'coordinator' else None,
                       delivery_kind=info['kind'], **{k: v for k, v in info.items() if k != 'kind'})
            if role != self.get_meta('active_role'):
                continue
            if info['kind'] == 'original':
                self.reviewed.add((info['evidence_id'], info['evidence_hash'], info['source_version']))
            if info['kind'] == 'report':
                self.delivered_reports.add(info['report_ref'])
            if info['kind'] == 'segment':
                coverage = self.get_meta('segment_delivery', {})
                key = digest([self.get_meta('active_delegation'), info['record_kind'], info['record_identity'], info['record_hash']])
                ranges = coverage.setdefault(key, [])
                ranges.append([info['offset'], info['end_offset']])
                self.put_meta('segment_delivery', coverage)
                record = self.read_record(info['record_kind'], info['record_identity'])
                if digest(record) != info['record_hash']:
                    raise Conflict('segmented record changed during delivery')
                end = 0
                for start, stop in sorted(ranges):
                    if start > end:
                        break
                    end = max(end, stop)
                if end >= len(original_json(record)):
                    if info['record_kind'] == 'evidence':
                        self.reviewed.add((record['id'], record['content_hash'], record['source_version']))
                    elif info['record_kind'] == 'report':
                        self.delivered_reports.add(info['record_identity'])

    def save_accepted_report(self, role, result):
        ref = 'report_' + uuid.uuid4().hex
        reports = self.get_meta('accepted_reports', {})
        reports[ref] = {'role': role, 'result': copy.deepcopy(result), 'report_hash': digest(result),
                        'goal_version': self.rt.state()['goal_version'],
                        'source_versions': {eid: [e['content_hash'], e['source_version']]
                                            for eid, e in self.rt.state()['evidence'].items()
                                            if eid in result['evidence_ids']}}
        self.put_meta('accepted_reports', reports)
        latest = self.get_meta('latest_report_refs', {})
        latest[role] = ref
        self.put_meta('latest_report_refs', latest)
        return ref

    def report_value(self, ref):
        report = self.get_meta('accepted_reports', {}).get(ref)
        if report is None:
            raise ToolContractError('UNKNOWN_REPORT', 'Unknown accepted report reference.', argument='report_refs',
                                    received=ref, expected_kind='accepted report_ref (report_...)',
                                    report_references=list(self.get_meta('accepted_reports', {})))
        return self.prepare_delivery({'report_ref': ref, **report, 'use': 'historical_background_not_new_diagnostic_support'},
                                     'report', report_ref=ref, report_hash=report['report_hash'])

    def handoff_context(self, source_refs=(), report_refs=()):
        values = []
        for ref in source_refs:
            values.append(self.source_value(self.read_source({'source_ref': ref})))
        values.extend(self.report_value(ref) for ref in report_refs)
        return values

    def validate_report_background(self, result):
        for ref in result.get('historical_report_refs', []):
            report = self.get_meta('accepted_reports', {}).get(ref)
            if report is None or ref not in self.delivered_reports:
                raise ToolContractError('REPORT_NOT_DELIVERED', 'Read or receive the accepted report before referencing it.', report_ref=ref)
            if report['goal_version'] != self.rt.state()['goal_version']:
                raise ToolContractError('REPORT_GOAL_CHANGED', 'Historical report belongs to an earlier task goal.', report_ref=ref)

    def read_segment(self, kind, identity, offset=0, max_bytes=8192, expected_record_hash=None):
        if expected_record_hash is None:
            raise ToolContractError('RECORD_VERSION_REQUIRED', 'Use the record_hash advertised by the oversized-record result.')
        value = self.read_record(kind, identity)
        page = segment(value, offset=offset, max_bytes=max_bytes, expected_record_hash=expected_record_hash)
        return self.prepare_delivery(page, 'segment', record_hash=page['record_hash'], record_kind=kind,
                                     record_identity=identity, offset=page['offset'], end_offset=page['end_offset'])

    def oversized_record(self, kind, identity, value):
        # Segment the stable stored record, not a transient delivery wrapper.
        value = self.read_record(kind, identity)
        return {'success': False, 'accepted': False, 'error_code': 'RECORD_EXCEEDS_REQUEST_CAPACITY',
                'error': 'Complete record does not fit this actual request. No original was delivered; read version-bound segments.',
                'details': {'kind': kind, 'identity': identity, 'record_hash': digest(value),
                            'total_utf8_bytes': len(original_json(value).encode()), 'offset_unit': 'unicode_characters',
                            'read': {'name': 'read_record_segment', 'arguments': {'kind': kind, 'identity': identity,
                                     'offset': 0, 'max_bytes': 8192, 'expected_record_hash': digest(value)}}}}
