import { useEffect, useState } from 'react';
import axios from 'axios';
import { delay } from '../uiTiming';
import './OpsView.css';

interface RequestInstance {
  id: string;
  request_id: string;
  cycle_period: string;
  state: string;
  retry_count_charge: number;
  retry_count_disbursement: number;
  failure_reason?: string;
  needs_review: boolean;
  review_note?: string;
  created_at: string;
}

interface LedgerEntry {
  id: string;
  instance_id: string;
  account: string;
  debit?: string;
  credit?: string;
  note: string;
  timestamp: string;
}

interface ChaosSnapshot {
  request_id: string;
  card_fail: boolean;
  disbursement_bounce: boolean;
  disbursement_bad_info: boolean;
}

function OpsView() {
  const [currentCycle, setCurrentCycle] = useState<string>('');
  const [instances, setInstances] = useState<RequestInstance[]>([]);
  const [ledger, setLedger] = useState<LedgerEntry[]>([]);
  const [chaosState, setChaosState] = useState<Record<string, ChaosSnapshot>>({});

  const fetchData = async () => {
    try {
      const cycleRes = await axios.get('http://localhost:8000/ops/current-cycle');
      setCurrentCycle(cycleRes.data.cycle_period);

      const instRes = await axios.get('http://localhost:8000/ops/instances');
      setInstances(instRes.data);

      const ledgerRes = await axios.get('http://localhost:8000/ops/ledger');
      // The backend returns append-only entries in insertion order.
      // Simply reversing the array guarantees the correct latest-to-oldest order
      // even if entries have the exact same timestamp.
      const sortedLedger = ledgerRes.data.reverse();
      setLedger(sortedLedger);

      // To keep it simple, we extract unique request_ids from instances to fetch their chaos state
      const requestIds = Array.from(new Set(instRes.data.map((i: any) => i.request_id)));
      const chaosData: Record<string, ChaosSnapshot> = {};
      for (const reqId of requestIds) {
        const chaosRes = await axios.get(`http://localhost:8000/ops/chaos/${reqId}`);
        chaosData[reqId as string] = chaosRes.data;
      }
      setChaosState(chaosData);
    } catch (e) {
      console.error(e);
    }
  };

  useEffect(() => {
    fetchData();
    // Retries/backoff run server-side in background threads (1s-4s between
    // attempts), so poll rather than relying on click-triggered refetches —
    // otherwise retry counts and state transitions never visibly animate.
    const interval = setInterval(fetchData, 1000);
    return () => clearInterval(interval);
  }, []);

  const advanceCycle = async () => {
    await axios.post('http://localhost:8000/ops/advance-cycle');
    await delay();
    fetchData();
  };

  const retriggerCycle = async () => {
    await axios.post('http://localhost:8000/ops/retrigger-current-cycle');
    await delay();
    fetchData();
  };

  const toggleChaos = async (reqId: string, type: 'card-fail' | 'disbursement-bounce' | 'disbursement-bad-info', enabled: boolean) => {
    await axios.post(`http://localhost:8000/ops/chaos/${reqId}/${type}`, { enabled });
    await delay();
    fetchData();
  };

  const simulateCrash = async (instanceId: string) => {
    await axios.post(`http://localhost:8000/ops/instances/${instanceId}/simulate-crash`);
    await delay();
    fetchData();
  };

  const resumeCrash = async (instanceId: string) => {
    await axios.post(`http://localhost:8000/ops/instances/${instanceId}/resume`);
    await delay();
    fetchData();
  };

  const runReconciliation = async () => {
    await axios.post('http://localhost:8000/ops/reconciliation/run');
    await delay();
    fetchData();
  };

  const injectUnmatched = async () => {
    await axios.post('http://localhost:8000/ops/reconciliation/inject-unmatched-bank-row', { amount: 1850 });
    await delay();
    fetchData();
  };

  // Chaos toggles are scoped per RentRequest (renter), not per instance —
  // the backend's ChaosControlPort is keyed on request_id, forward-looking
  // to whatever instance processes next. Instances accumulate one per
  // cycle, so rendering one row per instance would grow past the renter
  // count every advance and show duplicate, aliased checkboxes for the
  // same renter. Show exactly one row per renter: their most recent cycle.
  const latestInstancePerRequest = Object.values(
    instances.reduce((acc, i) => {
      const existing = acc[i.request_id];
      if (!existing || new Date(i.created_at) > new Date(existing.created_at)) {
        acc[i.request_id] = i;
      }
      return acc;
    }, {} as Record<string, RequestInstance>)
  );

  return (
    <div className="ops-view">
      <h1>Ops / God View</h1>

      <div className="ops-dashboard-grid">
        <div className="ops-column-left">
          <section className="ops-panel">
            <h2>Time Clock</h2>
            <p><strong>Current Cycle:</strong> {currentCycle || 'Not started'}</p>
            <div className="actions">
              <button onClick={advanceCycle}>Advance Cycle</button>
              <button onClick={retriggerCycle} className="secondary-btn">Retrigger Current Cycle</button>
            </div>
          </section>

          <section className="ops-panel">
            <h2>Reconciliation Sweep</h2>
            <div className="actions">
              <button onClick={runReconciliation}>Run Reconciliation</button>
              <button onClick={injectUnmatched} className="danger-btn">Inject Unmatched Bank Row</button>
            </div>
          </section>

          <section className="ops-panel">
            <h2>Chaos Injector & Instance Controls</h2>
            <div className="table-wrapper">
              <table>
                <thead>
                  <tr>
                    <th>Instance ID</th>
                    <th>State</th>
                    <th>Retries (C/D)</th>
                    <th>Card Fail</th>
                    <th>Disb Bounce</th>
                    <th>Bad Info</th>
                    <th>Crash Controls</th>
                  </tr>
                </thead>
                <tbody>
                  {latestInstancePerRequest.map((i) => (
                    <tr key={i.id} style={{ background: i.needs_review ? '#fef08a' : 'transparent' }}>
                      <td>
                        {i.id.slice(0, 8)}...
                        {i.needs_review && <div style={{ color: '#d97706', fontSize: '0.8rem', marginTop: '4px' }}>Flagged</div>}
                      </td>
                      <td>{i.state}</td>
                      <td>{i.retry_count_charge} / {i.retry_count_disbursement}</td>
                      <td>
                        <input 
                          type="checkbox" 
                          checked={chaosState[i.request_id]?.card_fail || false} 
                          onChange={(e) => toggleChaos(i.request_id, 'card-fail', e.target.checked)}
                        />
                      </td>
                      <td>
                        <input 
                          type="checkbox" 
                          checked={chaosState[i.request_id]?.disbursement_bounce || false} 
                          onChange={(e) => toggleChaos(i.request_id, 'disbursement-bounce', e.target.checked)}
                        />
                      </td>
                      <td>
                        <input 
                          type="checkbox" 
                          checked={chaosState[i.request_id]?.disbursement_bad_info || false} 
                          onChange={(e) => toggleChaos(i.request_id, 'disbursement-bad-info', e.target.checked)}
                        />
                      </td>
                      <td>
                        <button onClick={() => simulateCrash(i.id)} className="danger-btn sm-btn">Crash</button>
                        <button onClick={() => resumeCrash(i.id)} className="sm-btn">Resume</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <div className="ops-column-right">
          <section className="ops-panel h-full">
            <h2>Global Ledger</h2>
            <div className="table-wrapper ledger-table">
              <table>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Account</th>
                    <th>Debit</th>
                    <th>Credit</th>
                    <th>Note</th>
                  </tr>
                </thead>
                <tbody>
                  {ledger.map((l) => (
                    <tr key={l.id}>
                      <td>{new Date(l.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', fractionalSecondDigits: 3 })}</td>
                      <td>{l.account}</td>
                      <td className="debit">{l.debit ? `$${l.debit}` : '-'}</td>
                      <td className="credit">{l.credit ? `$${l.credit}` : '-'}</td>
                      <td style={{ fontSize: '0.85rem' }}>{l.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

export default OpsView;
