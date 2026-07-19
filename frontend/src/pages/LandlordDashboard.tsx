import { useEffect, useState } from 'react';
import axios from 'axios';
import { delay } from '../uiTiming';
import './LandlordDashboard.css';

interface RentRequest {
  id: string;
  renter_id: string;
  amount: string;
  due_day: number;
  status: string;
  created_at: string;
}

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

function LandlordDashboard() {
  const [rentRequests, setRentRequests] = useState<RentRequest[]>([]);
  const [instances, setInstances] = useState<RequestInstance[]>([]);
  const [newAmount, setNewAmount] = useState('');
  const [newRenterId, setNewRenterId] = useState('');

  const fetchData = async () => {
    const rr = await axios.get('http://localhost:8000/landlord/rent-requests');
    setRentRequests(rr.data);
    const ins = await axios.get('http://localhost:8000/ops/instances');
    const sortedInstances = [...ins.data].sort(
      (a: RequestInstance, b: RequestInstance) =>
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    );
    setInstances(sortedInstances);
  };

  useEffect(() => {
    fetchData();
    // Retries/backoff run server-side in background threads (1s-4s between
    // attempts), so poll rather than relying on click-triggered refetches —
    // otherwise retry counts and state transitions never visibly animate.
    const interval = setInterval(fetchData, 1000);
    return () => clearInterval(interval);
  }, []);

  const createRentRequest = async () => {
    if (!newAmount || !newRenterId) return;
    await axios.post('http://localhost:8000/landlord/rent-requests', {
      amount: newAmount,
      renter_id: newRenterId,
      landlord_id: 'landlord-1', // hard‑coded demo landlord
      due_day: 1,
    });
    setNewAmount('');
    setNewRenterId('');
    await delay();
    fetchData();
  };

  const fixPayoutInfo = async (instanceId: string) => {
    await axios.post(`http://localhost:8000/landlord/instances/${instanceId}/fix-payout-info`);
    await delay();
    fetchData();
  };

  return (
    <div className="landlord-dashboard">
      <h1>Landlord Dashboard</h1>
      <section className="create-form">
        <h2>Create Rent Request</h2>
        <input
          type="text"
          placeholder="Renter ID"
          value={newRenterId}
          onChange={(e) => setNewRenterId(e.target.value)}
        />
        <input
          type="number"
          placeholder="Amount"
          value={newAmount}
          onChange={(e) => setNewAmount(e.target.value)}
        />
        <button onClick={createRentRequest}>Create</button>
      </section>

      <section className="requests-list">
        <h2>Existing Rent Requests</h2>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Renter</th>
              <th>Amount</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rentRequests.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.renter_id}</td>
                <td>{r.amount}</td>
                <td>{r.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="instances-list">
        <h2>Cycle Instances</h2>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Request ID</th>
              <th>Cycle</th>
              <th>State</th>
              <th>Retries (C/D)</th>
              <th>Failure/Notes</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {instances.map((i) => (
              <tr key={i.id} style={{ background: i.needs_review ? '#fef08a' : 'transparent' }}>
                <td>{i.id.slice(0, 8)}...</td>
                <td>{i.request_id.slice(0, 8)}...</td>
                <td>{i.cycle_period}</td>
                <td>{i.state}</td>
                <td>{i.retry_count_charge} / {i.retry_count_disbursement}</td>
                <td>
                  {i.failure_reason && <div style={{ color: 'red' }}>{i.failure_reason}</div>}
                  {i.needs_review && <div style={{ color: 'orange' }}>Review: {i.review_note}</div>}
                </td>
                <td>
                  {i.state === 'HELD_PENDING_INFO' && (
                    <button onClick={() => fixPayoutInfo(i.id)}>Fix Payout</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

export default LandlordDashboard;
