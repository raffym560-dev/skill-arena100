from flask import Flask, request, jsonify, render_template_string
from flask_cors import CORS
import sqlite3
import os
from datetime import datetime, timedelta

app = Flask(__name__)
CORS(app)

DB_NAME = "skill_arena.db"

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Users table with subscription expiry time for FOMO coin selling restriction
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            identifier TEXT UNIQUE,  -- Gmail ya Mobile Number
            password TEXT,
            fomo_coins INTEGER DEFAULT 0,
            referred_by TEXT,
            subscription_expires_at TIMESTAMP DEFAULT NULL
        )
    ''')
    
    # Transactions table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS transactions (
            trx_id TEXT PRIMARY KEY,
            user_id TEXT,
            amount INTEGER,
            hours INTEGER,
            reward INTEGER,
            status TEXT DEFAULT 'pending'
        )
    ''')
    
    # Check if user_id column exists in transactions (for safe migration)
    cursor.execute("PRAGMA table_info(transactions)")
    columns = [column[1] for column in cursor.fetchall()]
    if 'user_id' not in columns:
        cursor.execute("ALTER TABLE transactions ADD COLUMN user_id TEXT;")

    # Check if subscription_expires_at column exists in users (for safe migration)
    cursor.execute("PRAGMA table_info(users)")
    user_columns = [column[1] for column in cursor.fetchall()]
    if 'subscription_expires_at' not in user_columns:
        cursor.execute("ALTER TABLE users ADD COLUMN subscription_expires_at TIMESTAMP DEFAULT NULL;")

    # Withdrawals table (Updated for FOMO Coin selling / Payout)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            method TEXT,
            account_title TEXT,
            account_number TEXT,
            fomo_spent INTEGER,
            amount_pkr REAL,
            status TEXT DEFAULT 'pending'
        )
    ''')
    
    conn.commit()
    conn.close()

init_db()

# --- AUTHENTICATION APIS ---

@app.route('/api/register', methods=['POST'])
def register_user():
    data = request.json
    identifier = data.get('identifier', '').strip().lower()
    password = data.get('password', '').strip()
    referrer_id = data.get('referrer_id', '').strip()

    if not identifier or not password:
        return jsonify({"success": False, "message": "❌ Email ya Mobile Number aur Password lazmi hain!"}), 400

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("SELECT user_id FROM users WHERE identifier = ?", (identifier,))
    if cursor.fetchone():
        conn.close()
        return jsonify({"success": False, "message": "⚠️ Yeh Email ya Mobile Number pehle se registered hai. Login karein!"}), 400

    user_id = 'USER_' + os.urandom(3).hex().upper()

    try:
        cursor.execute('''
            INSERT INTO users (user_id, identifier, password, fomo_coins, referred_by)
            VALUES (?, ?, ?, 0, ?)
        ''', (user_id, identifier, password, referrer_id if referrer_id else None))
        conn.commit()
    except Exception as e:
        conn.close()
        return jsonify({"success": False, "message": "❌ Registration failed database error."}), 500

    conn.close()
    return jsonify({
        "success": True, 
        "message": "✅ Account successfully created!", 
        "user_id": user_id
    })

@app.route('/api/login', methods=['POST'])
def login_user():
    data = request.json
    identifier = data.get('identifier', '').strip().lower()
    password = data.get('password', '').strip()

    if not identifier or not password:
        return jsonify({"success": False, "message": "❌ Credentials poori tarah enter karein!"}), 400

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, fomo_coins FROM users WHERE identifier = ? AND password = ?", (identifier, password))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return jsonify({"success": False, "message": "❌ Galat Email/Mobile ya Password!"}), 400

    return jsonify({
        "success": True,
        "message": "✅ Login Successful!",
        "user_id": row[0],
        "fomo_coins": row[1]
    })

@app.route('/api/submit-payment', methods=['POST'])
def submit_payment():
    data = request.json
    trx_id = data.get('trx_id', '').strip().upper()
    user_id = data.get('user_id', '').strip()
    price = data.get('price')
    hours = data.get('hours')
    reward = data.get('reward')

    if not trx_id or len(trx_id) < 5 or not user_id:
        return jsonify({"success": False, "message": "❌ Invalid Transaction ID or User ID!"}), 400

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
    if not cursor.fetchone():
        conn.close()
        return jsonify({"success": False, "message": "❌ Invalid user session. Dobara login karein!"}), 400

    cursor.execute("SELECT status FROM transactions WHERE trx_id = ?", (trx_id,))
    row = cursor.fetchone()
    
    if row:
        conn.close()
        return jsonify({"success": False, "message": "⚠️ Yeh Transaction ID pehle hi submit ki ja chuki hai!"}), 400

    cursor.execute('''
        INSERT INTO transactions (trx_id, user_id, amount, hours, reward, status)
        VALUES (?, ?, ?, ?, ?, 'pending')
    ''', (trx_id, user_id, price, hours, reward))
    conn.commit()
    conn.close()

    return jsonify({"success": True, "message": "⏳ Payment submitted! Waiting for Admin Approval."})

@app.route('/api/redeem-pass', methods=['POST'])
def redeem_pass():
    data = request.json
    user_id = data.get('user_id')
    
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT fomo_coins, subscription_expires_at FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"success": False, "message": "User not found"})
    
    coins, expiry_str = row[0], row[1]
    
    # CHANGED: 3000 replaced with 500
    if coins < 500:
        conn.close()
        return jsonify({"success": False, "message": "Insufficient FOMO coins!"})

    # Calculate new expiry (1 hour added)
    now = datetime.now()
    if expiry_str:
        try:
            current_expiry = datetime.strptime(expiry_str, "%Y-%m-%d %H:%M:%S")
            base_time = max(now, current_expiry)
        except:
            base_time = now
    else:
        base_time = now
    
    new_expiry = base_time + timedelta(hours=1)

    # CHANGED: Deducting 500 coins instead of 3000
    cursor.execute("UPDATE users SET fomo_coins = fomo_coins - 500, subscription_expires_at = ? WHERE user_id = ?", 
                   (new_expiry.strftime("%Y-%m-%d %H:%M:%S"), user_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "Success! 500 FOMO redeemed for 1-Hour Pass.", "expires_at": new_expiry.strftime("%Y-%m-%d %H:%M:%S")})

@app.route('/api/submit-withdrawal', methods=['POST'])
def submit_withdrawal():
    data = request.json
    user_id = data.get('user_id')
    method = data.get('method')
    title = data.get('title', '').strip()
    acc = data.get('acc', '').strip()
    fomo_coins_to_sell = data.get('fomo_coins')

    if not user_id or not method or not title or not acc or not fomo_coins_to_sell:
        return jsonify({"success": False, "message": "❌ Invalid withdrawal details!"}), 400

    try:
        fomo_coins_to_sell = int(fomo_coins_to_sell)
    except ValueError:
        return jsonify({"success": False, "message": "❌ Invalid FOMO coins amount!"}), 400

    if fomo_coins_to_sell < 100:
        return jsonify({"success": False, "message": "❌ Kam az kam 100 FOMO coins sell karna lazmi hain!"}), 400

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute("SELECT fomo_coins, subscription_expires_at FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"success": False, "message": "❌ User not found!"}), 400

    current_coins = row[0]
    expiry_str = row[1]

    is_subscription_active_at_request = False
    if expiry_str:
        try:
            expiry_time = datetime.strptime(expiry_str, "%Y-%m-%d %H:%M:%S")
            if datetime.now() < expiry_time:
                is_subscription_active_at_request = True
        except:
            pass

    if not is_subscription_active_at_request:
        cursor.execute("UPDATE users SET fomo_coins = 0, subscription_expires_at = NULL WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()
        return jsonify({"success": False, "message": "❌ Aap ki subscription khatam ho chuki thi, isliye aap withdrawal request nahi bhej sakte!"}), 400

    if current_coins < fomo_coins_to_sell:
        conn.close()
        return jsonify({"success": False, "message": f"❌ Aap ke pas itnay FOMO coins nahi hain! (Available: {current_coins})"}), 400

    amount_pkr = fomo_coins_to_sell * 0.04

    cursor.execute("UPDATE users SET fomo_coins = fomo_coins - ? WHERE user_id = ?", (fomo_coins_to_sell, user_id))
    cursor.execute('''
        INSERT INTO withdrawals (user_id, method, account_title, account_number, fomo_spent, amount_pkr, status)
        VALUES (?, ?, ?, ?, ?, ?, 'pending')
    ''', (user_id, method, title, acc, fomo_coins_to_sell, amount_pkr))
    
    conn.commit()
    conn.close()

    return jsonify({"success": True, "message": "✅ FOMO coins sell request submitted successfully! Waiting for Admin approval."})

@app.route('/api/check-status/<trx_id>', methods=['GET'])
def check_status(trx_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT status, hours, reward, user_id FROM transactions WHERE trx_id = ?", (trx_id.upper(),))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return jsonify({"status": "not_found"})

    status, hours, reward, user_id = row
    return jsonify({
        "status": status,
        "hours": hours,
        "reward": reward,
        "user_id": user_id
    })

@app.route('/api/user-data/<user_id>', methods=['GET'])
def get_user_data(user_id):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT fomo_coins, subscription_expires_at FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"success": False, "message": "User not found"})
    
    coins, expiry_str = row[0], row[1]
    
    if expiry_str:
        try:
            expiry_time = datetime.strptime(expiry_str, "%Y-%m-%d %H:%M:%S")
            if datetime.now() >= expiry_time:
                cursor.execute("UPDATE users SET fomo_coins = 0, subscription_expires_at = NULL WHERE user_id = ?", (user_id,))
                conn.commit()
                coins = 0
        except:
            pass

    conn.close()
    return jsonify({"success": True, "fomo_coins": coins})

@app.route('/api/apply-referral', methods=['POST'])
def apply_referral():
    data = request.json
    user_id = data.get('user_id')
    referrer_id = data.get('referrer_id')

    if not user_id or not referrer_id or user_id == referrer_id:
        return jsonify({"success": False, "message": "Invalid referral."})

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("SELECT referred_by FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"success": False, "message": "User not found."})
    
    if row[0]:
        conn.close()
        return jsonify({"success": False, "message": "Aap pehle hi referral code use kar chuke hain."})

    cursor.execute("SELECT user_id FROM users WHERE user_id = ?", (referrer_id,))
    if not cursor.fetchone():
        conn.close()
        return jsonify({"success": False, "message": "Invalid referrer code."})

    cursor.execute("UPDATE users SET referred_by = ? WHERE user_id = ?", (referrer_id, user_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "Referral applied successfully!"})

@app.route('/admin', methods=['GET'])
def admin_panel():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("SELECT trx_id, user_id, amount, hours, status FROM transactions")
    rows = cursor.fetchall()

    cursor.execute("SELECT id, user_id, method, account_title, account_number, fomo_spent, amount_pkr, status FROM withdrawals")
    withdrawal_rows = cursor.fetchall()
    
    conn.close()

    rows_html = ""
    for r in rows:
        status_color = "#f59e0b" if r[4] == 'pending' else "#10b981"
        action_btn = f"<button onclick=\"approveTrx('{r[0]}')\" style='background:#10b981; color:white; border:none; padding:6px 12px; border-radius:4px; cursor:pointer;'>Approve</button>" if r[4] == 'pending' else "<b>Approved</b>"
        rows_html += f"""
            <tr style="border-bottom: 1px solid #334155;">
                <td style="padding:10px;"><b>{r[0]}</b></td>
                <td style="padding:10px; font-size:12px; color:#94a3b8;">{r[1]}</td>
                <td style="padding:10px;">{r[2]} PKR</td>
                <td style="padding:10px;">{r[3]} Hour(s)</td>
                <td style="padding:10px; color:{status_color}; font-weight:bold;">{r[4].upper()}</td>
                <td style="padding:10px;">{action_btn}</td>
            </tr>
        """

    withdrawals_html = ""
    for w in withdrawal_rows:
        w_status_color = "#f59e0b" if w[7] == 'pending' else "#10b981"
        w_action_btn = f"<button onclick=\"approveWithdrawal('{w[0]}')\" style='background:#10b981; color:white; border:none; padding:6px 12px; border-radius:4px; cursor:pointer;'>Pay & Approve</button>" if w[7] == 'pending' else "<b>Paid</b>"
        withdrawals_html += f"""
            <tr style="border-bottom: 1px solid #334155;">
                <td style="padding:10px; font-size:12px; color:#94a3b8;">{w[1]}</td>
                <td style="padding:10px;"><b>{w[2]}</b></td>
                <td style="padding:10px;">{w[3]}</td>
                <td style="padding:10px;">{w[4]}</td>
                <td style="padding:10px; color:var(--green); font-weight:bold;">{w[5]} FOMO ➔ {w[6]} PKR</td>
                <td style="padding:10px; color:{w_status_color}; font-weight:bold;">{w[7].upper()}</td>
                <td style="padding:10px;">{w_action_btn}</td>
            </tr>
        """

    admin_html = f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <title>Skill Arena - Admin Panel</title>
        <style>
            :root {{ --green: #10b981; }}
            body {{ background: #090d16; color: #f8fafc; font-family: 'Segoe UI', sans-serif; padding: 30px; }}
            .box {{ max-width: 950px; margin: auto; background: #131c2e; padding: 25px; border-radius: 12px; border: 1px solid #334155; margin-bottom: 30px; }}
            table {{ width: 100%; border-collapse: collapse; margin-top: 20px; text-align: left; }}
            th {{ background: #1e293b; padding: 12px; }}
            h2 {{ color: #3b82f6; border-left: 4px solid #3b82f6; padding-left: 10px; }}
        </style>
    </head>
    <body>
        <div class="box">
            <h2>🔒 Admin Dashboard - Payment Approvals (Trx & Referral Rewards)</h2>
            <table>
                <tr>
                    <th>Transaction ID</th>
                    <th>User ID</th>
                    <th>Amount</th>
                    <th>Pass Duration</th>
                    <th>Status</th>
                    <th>Action</th>
                </tr>
                {rows_html if rows_html else "<tr><td colspan='6' style='text-align:center; padding:20px; color:#94a3b8;'>No pending transactions found.</td></tr>"}
            </table>
        </div>

        <div class="box">
            <h2>💸 Admin Dashboard - FOMO Coin Selling Requests</h2>
            <table>
                <tr>
                    <th>User ID</th>
                    <th>Wallet</th>
                    <th>Account Title</th>
                    <th>Account Number</th>
                    <th>Coins Sold / Payout</th>
                    <th>Status</th>
                    <th>Action</th>
                </tr>
                {withdrawals_html if withdrawals_html else "<tr><td colspan='7' style='text-align:center; padding:20px; color:#94a3b8;'>No pending withdrawal requests found.</td></tr>"}
            </table>
        </div>

        <script>
            const API_BASE = window.location.origin;

            async function approveTrx(trxId) {{
                let res = await fetch(API_BASE + '/api/admin/approve', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ trx_id: trxId }})
                }});
                let data = await res.json();
                alert(data.message);
                location.reload();
            }}

            async function approveWithdrawal(wId) {{
                let res = await fetch(API_BASE + '/api/admin/approve-withdrawal', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ id: wId }})
                }});
                let data = await res.json();
                alert(data.message);
                location.reload();
            }}
        </script>
    </body>
    </html>
    """
    return render_template_string(admin_html)

@app.route('/api/admin/approve', methods=['POST'])
def admin_approve():
    data = request.json
    trx_id = data.get('trx_id')
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("SELECT user_id, status, hours FROM transactions WHERE trx_id = ?", (trx_id,))
    trx_row = cursor.fetchone()
    if not trx_row:
        conn.close()
        return jsonify({"success": False, "message": "Transaction not found."})
    
    user_id, status, hours = trx_row
    if status == 'approved':
        conn.close()
        return jsonify({"success": True, "message": "Already approved."})

    cursor.execute("SELECT subscription_expires_at FROM users WHERE user_id = ?", (user_id,))
    u_row = cursor.fetchone()
    expiry_str = u_row[0] if u_row else None

    now = datetime.now()
    if expiry_str:
        try:
            current_expiry = datetime.strptime(expiry_str, "%Y-%m-%d %H:%M:%S")
            base_time = max(now, current_expiry)
        except:
            base_time = now
    else:
        base_time = now

    new_expiry = base_time + timedelta(hours=hours)

    cursor.execute("SELECT COUNT(*) FROM transactions WHERE user_id = ? AND status = 'approved'", (user_id,))
    approved_count = cursor.fetchone()[0]

    cursor.execute("UPDATE transactions SET status = 'approved' WHERE trx_id = ?", (trx_id,))
    cursor.execute("UPDATE users SET subscription_expires_at = ? WHERE user_id = ?", (new_expiry.strftime("%Y-%m-%d %H:%M:%S"), user_id))

    if approved_count == 0:
        cursor.execute("UPDATE users SET fomo_coins = fomo_coins + 25 WHERE user_id = ?", (user_id,))
        
        cursor.execute("SELECT referred_by FROM users WHERE user_id = ?", (user_id,))
        ref_row = cursor.fetchone()
        if ref_row and ref_row[0]:
            referrer_id = ref_row[0]
            cursor.execute("UPDATE users SET fomo_coins = fomo_coins + 25 WHERE user_id = ?", (referrer_id,))

    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "✅ Transaction Approved & Pass Activated Successfully!"})

@app.route('/api/admin/approve-withdrawal', methods=['POST'])
def admin_approve_withdrawal():
    data = request.json
    w_id = data.get('id')
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("UPDATE withdrawals SET status = 'approved' WHERE id = ?", (w_id,))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "✅ Withdrawal Approved Successfully!"})

@app.route('/')
def index():
    html_content = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Skill Arena - Hub & Games</title>
    <style>
        :root {
            --bg-dark: #0f172a;
            --panel-bg: #1e293b;
            --accent: #3b82f6;
            --accent-hover: #2563eb;
            --green: #10b981;
            --red: #ef4444;
            --gold: #f59e0b;
            --purple: #8b5cf6;
            --text: #f8fafc;
        }
        * { box-sizing: border-box; }
        body { margin: 0; font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: var(--bg-dark); color: var(--text); }
        header { background-color: var(--panel-bg); padding: 15px 30px; display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #334155; position: sticky; top: 0; z-index: 100; }
        .logo { font-size: 22px; font-weight: bold; color: var(--accent); letter-spacing: 1px; }
        .stats-bar { display: flex; gap: 12px; font-size: 14px; flex-wrap: wrap; align-items: center; }
        .stat-item { background: #334155; padding: 6px 12px; border-radius: 6px; border: 1px solid #475569; }
        .stat-value { font-weight: bold; color: var(--gold); }
        .btn-withdraw-nav { background: var(--green); color: white; border: none; padding: 8px 16px; border-radius: 6px; cursor: pointer; font-weight: bold; }
        .container { max-width: 1200px; margin: 30px auto; padding: 0 20px; }
        h2 { border-left: 4px solid var(--accent); padding-left: 10px; margin-top: 35px; color: #cbd5e1; }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 20px; margin-bottom: 30px; }
        .games-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 20px; margin-bottom: 30px; }
        .card { background: var(--panel-bg); border: 2px solid #334155; border-radius: 12px; padding: 25px; text-align: center; transition: all 0.2s ease-in-out; }
        .card:hover { transform: translateY(-5px); border-color: var(--accent); }
        .game-card { background: linear-gradient(135deg, #1e293b, #0f172a); border: 2px solid #334155; border-radius: 12px; padding: 25px; text-align: center; transition: all 0.2s; cursor: pointer; }
        .game-card:hover { transform: scale(1.03); border-color: var(--green); box-shadow: 0 5px 15px rgba(16,185,129,0.3); }
        .game-icon { font-size: 40px; margin-bottom: 10px; }
        .game-title { font-weight: bold; font-size: 17px; color: #f8fafc; }
        .price { font-size: 32px; font-weight: bold; color: var(--green); margin: 10px 0; }
        .target-box { background: #0f172a; padding: 10px; border-radius: 6px; margin: 15px 0; font-size: 14px; border: 1px solid #334155; }
        .btn { background: var(--accent); color: white; border: none; padding: 12px 24px; border-radius: 6px; cursor: pointer; font-weight: bold; width: 100%; font-size: 15px; }
        .btn:hover { background: var(--accent-hover); }
        .btn-points { background: var(--purple); }
        .modal { display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0, 0, 0, 0.88); justify-content: center; align-items: center; z-index: 1000; padding: 10px; }
        
        #game-modal, #puzzle-modal, #memory-modal, #word-escape-modal, #word-search-modal {
            background: #090d16;
            padding: 0;
            flex-direction: column;
        }
        .game-fullscreen-container {
            width: 100vw;
            height: 100vh;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
            position: relative;
            background: #181e28;
        }
        .game-top-bar {
            position: absolute;
            top: 15px;
            width: 100%;
            display: flex;
            justify-content: space-between;
            padding: 0 30px;
            z-index: 10;
            align-items: center;
        }

        .info-card { background: #0f172a; padding: 15px; border-radius: 8px; margin: 15px 0; text-align: left; border-left: 4px solid var(--green); font-size: 14px; }
        .form-input, .form-select { width: 100%; padding: 12px; margin: 8px 0; border-radius: 6px; border: 1px solid #334155; background: #0f172a; color: white; font-size: 14px; }
        .close-btn { background: var(--red); margin-top: 10px; }
        
        canvas { background: #181e28; border: 2px solid var(--accent); border-radius: 8px; display: block; box-shadow: 0 0 25px rgba(59, 130, 246, 0.3); }

        .mobile-controls {
            display: flex;
            gap: 12px;
            margin-top: 15px;
            justify-content: center;
            align-items: center;
            flex-wrap: wrap;
        }
        .ctrl-btn {
            background: rgba(59, 130, 246, 0.85);
            color: white;
            border: 2px solid #60a5fa;
            padding: 14px 22px;
            font-size: 18px;
            font-weight: bold;
            border-radius: 10px;
            cursor: pointer;
            user-select: none;
            box-shadow: 0 4px 10px rgba(0,0,0,0.3);
            touch-action: manipulation;
        }
        .ctrl-btn:active {
            background: #2563eb;
            transform: scale(0.95);
        }

        .ws-container {
            background: rgba(255, 255, 255, 0.08);
            border: 2px solid rgba(255, 255, 255, 0.15);
            padding: 25px;
            border-radius: 15px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.5);
            text-align: center;
            backdrop-filter: blur(10px);
            max-width: 450px;
        }
        .ws-grid {
            display: grid;
            grid-template-columns: repeat(8, 40px);
            grid-template-rows: repeat(8, 40px);
            gap: 5px;
            justify-content: center;
            margin-bottom: 20px;
        }
        .ws-cell {
            background: rgba(255, 255, 255, 0.15);
            border-radius: 6px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 18px;
            font-weight: bold;
            cursor: pointer;
            transition: 0.2s;
            user-select: none;
        }
        .ws-cell:hover { background: rgba(255, 255, 255, 0.3); }
        .ws-cell.selected { background: #e67e22 !important; color: white; transform: scale(0.95); }
        .ws-cell.found { background: #2ecc71 !important; color: white; }
        .ws-word-list { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-bottom: 20px; }
        .ws-word-tag {
            background: rgba(0, 0, 0, 0.3);
            padding: 5px 12px;
            border-radius: 20px;
            font-size: 13px;
            font-weight: bold;
            border: 1px solid rgba(255, 255, 255, 0.2);
            transition: 0.3s;
        }
        .ws-word-tag.completed { background: #2ecc71; text-decoration: line-through; opacity: 0.7; }

        .we-container {
            background: rgba(255, 255, 255, 0.08);
            border: 2px solid rgba(255, 255, 255, 0.15);
            padding: 30px;
            border-radius: 15px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.5);
            width: 400px;
            text-align: center;
            backdrop-filter: blur(10px);
        }
        .we-level-indicator {
            font-size: 14px;
            color: #bdc3c7;
            margin-bottom: 15px;
            text-transform: uppercase;
            letter-spacing: 2px;
        }
        .we-door-status { font-size: 60px; margin: 10px 0; }
        .we-riddle-box {
            background: rgba(0, 0, 0, 0.3);
            padding: 15px;
            border-radius: 8px;
            font-size: 18px;
            margin: 20px 0;
            border-left: 4px solid #f39c12;
            text-align: left;
            line-height: 1.5;
        }
        .we-input-group { display: flex; gap: 10px; margin-top: 15px; }
        .we-input-group input[type="text"] {
            flex: 1; padding: 12px; font-size: 16px; border: none; border-radius: 6px; outline: none;
            background: rgba(255, 255, 255, 0.9); color: #333; text-align: center; text-transform: uppercase; font-weight: bold;
        }
        .we-message { margin-top: 15px; font-size: 15px; font-weight: bold; min-height: 25px; }
        .we-hint-text { margin-top: 10px; font-size: 13px; color: #3498db; cursor: pointer; text-decoration: underline; }
        
        @keyframes shake {
            0% { transform: translateX(0); }
            25% { transform: translateX(-5px); }
            50% { transform: translateX(5px); }
            75% { transform: translateX(-5px); }
            100% { transform: translateX(0); }
        }
        .shake { animation: shake 0.3s ease-in-out; }

        .memory-game-box {
            background: linear-gradient(135deg, #1e3c72, #2a5298);
            padding: 20px;
            border-radius: 15px;
            box-shadow: 0 10px 25px rgba(0,0,0,0.5);
            display: flex;
            flex-direction: column;
            align-items: center;
        }
        .memory-stats {
            display: flex; gap: 20px; font-size: 16px; margin-bottom: 15px;
            background: rgba(255, 255, 255, 0.1); padding: 6px 16px; border-radius: 20px;
        }
        .memory-grid {
            display: grid; grid-template-columns: repeat(6, 75px); grid-template-rows: repeat(5, 90px); gap: 10px; perspective: 1000px;
        }
        .m-card { width: 75px; height: 90px; position: relative; transform-style: preserve-3d; transition: transform 0.4s ease; cursor: pointer; }
        .m-card.flip { transform: rotateY(180deg); }
        .m-card-face {
            position: absolute; width: 100%; height: 100%; backface-visibility: hidden;
            display: flex; align-items: center; justify-content: center; border-radius: 8px;
            box-shadow: 0 4px 8px rgba(0,0,0,0.2); font-size: 32px; user-select: none;
        }
        .m-card-front { background: linear-gradient(145deg, #f0f0f0, #d0d0d0); color: #333; transform: rotateY(180deg); }
        .m-card-back { background: linear-gradient(145deg, #ff7e5f, #feb47b); color: white; font-size: 24px; font-weight: bold; }
    </style>
</head>
<body>

    <!-- Auth Modal (Mandatory Login / Register) -->
    <div id="auth-modal" class="modal">
        <div class="modal-box" style="max-width: 400px; text-align: center; background: var(--panel-bg); padding: 30px; border-radius: 12px; border: 1px solid #334155;">
            <h3 id="auth-title" style="color: var(--accent);">🔐 Create Your Account</h3>
            <p style="font-size: 13px; color: #94a3b8; margin-bottom: 20px;">Subscription lene aur referral link banane ke liye pehle account banayein.</p>
            
            <input type="text" id="auth-identifier" class="form-input" placeholder="Gmail Address or Mobile Number">
            <input type="password" id="auth-password" class="form-input" placeholder="Password">
            
            <button id="auth-btn" class="btn" style="margin-top: 15px;" onclick="handleAuthSubmit()">Register & Get Unique ID</button>
            
            <p id="auth-switch-text" style="font-size: 13px; margin-top: 15px; color: #cbd5e1; cursor: pointer;" onclick="toggleAuthMode()">
                Pehle se account hai? <span style="color: var(--accent); text-decoration: underline;">Login karein</span>
            </p>
        </div>
    </div>

    <header>
        <div class="logo">⚡ Skill Arena Hub</div>
        <div class="stats-bar">
            <div class="stat-item">User ID: <span id="my-uid-display" class="stat-value" style="color: #60a5fa;">...</span></div>
            <div class="stat-item">Time: <span id="timer-display" class="stat-value" style="color: var(--red);">No Pass</span></div>
            <div class="stat-item">FOMO Coins: <span id="points-display" class="stat-value">0</span></div>
            <button class="btn-withdraw-nav" onclick="openWithdrawModal()">💸 Sell FOMO Coins</button>
        </div>
    </header>

    <div class="container">
        <!-- Invite & Earn Banner -->
        <div class="card" style="background: linear-gradient(135deg, #1e1b4b, #312e81); border: 2px solid #6366f1; text-align: left; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 15px;">
            <div>
                <h3 style="color: #a5b4fc; margin-top: 0;">🎁 Invite & Earn Feature</h3>
                <p style="color: #cbd5e1; font-size: 14px; margin: 5px 0;">Apne dost ko invite karein! Jab aapka dost pehli subscription purchase karega, toh aapko <b>25 FOMO Coins</b> gift milenge aur dost ko bhi <b>25 FOMO Coins</b> free milenge!</p>
            </div>
            <div style="background: #1e293b; padding: 12px; border-radius: 8px; border: 1px solid #4f46e5; min-width: 280px;">
                <span style="font-size: 12px; color: #94a3b8;">Aapka Unique Referral Link:</span>
                <div style="display: flex; gap: 5px; margin-top: 5px;">
                    <input type="text" id="my-ref-link" class="form-input" style="margin: 0; font-size: 12px; padding: 6px;" readonly>
                    <button class="btn" style="width: auto; padding: 6px 12px; font-size: 12px;" onclick="copyRefLink()">Copy</button>
                </div>
            </div>
        </div>

        <div style="background: rgba(245, 158, 11, 0.15); border: 1px solid var(--gold); padding: 12px 18px; border-radius: 8px; margin-top: 20px; font-size: 14px; color: #fde68a;">
            ⚠️ <b>Important Rule:</b> Aap apne FOMO coins sirf apni active subscription timing ke andar hi sell kar sakte hain! Agar subscription khatam ho gayi, toh aapke coins automatically <b>0</b> ho jayenge.
        </div>

        <h2>🔥 Subscription Passes (Buy with Cash)</h2>
        <div class="grid">
            <div class="card">
                <h3>1 Hour Pass</h3>
                <div class="price">50 PKR</div>
                <div class="target-box">🚀 Unlimited Games Access<br><span style="color: var(--green);">Duration: 1 Hour</span></div>
                <button class="btn" onclick="openPayment(1, 50, 200)">Buy 1H Pass</button>
            </div>
            <div class="card">
                <h3>2 Hours Pass</h3>
                <div class="price">100 PKR</div>
                <div class="target-box">🚀 Unlimited Games Access<br><span style="color: var(--green);">Duration: 2 Hours</span></div>
                <button class="btn" onclick="openPayment(2, 100, 300)">Buy 2H Pass</button>
            </div>
            <div class="card">
                <h3>3 Hours Pass</h3>
                <div class="price">180 PKR</div>
                <div class="target-box">🚀 Unlimited Games Access<br><span style="color: var(--green);">Duration: 3 Hours</span></div>
                <button class="btn" onclick="openPayment(3, 180, 400)">Buy 3H Pass</button>
            </div>
        </div>

        <h2>💎 FOMO Coin Redemption</h2>
        <div class="grid" style="grid-template-columns: 1fr;">
            <div class="card" style="display: flex; justify-content: space-between; align-items: center; text-align: left;">
                <div>
                    <h3>Redeem Accumulated FOMO Coins</h3>
                    <!-- CHANGED: 3000 replaced with 500 in UI text -->
                    <p style="color: #94a3b8; margin: 5px 0;">Use <b>500 FOMO Coins</b> to instantly unlock a 1-Hour Pass!</p>
                </div>
                <!-- CHANGED: 3000 replaced with 500 in button text -->
                <button class="btn btn-points" style="width: 240px;" onclick="redeemPointsPass()">Redeem 500 FOMO</button>
            </div>
        </div>

        <h2>🎮 Game Zone</h2>
        <div class="games-grid">
            <div class="game-card" onclick="startCyberEscapeGame()">
                <div class="game-icon">🏎️</div>
                <div class="game-title">Cyber Escape: Passcode Runner</div>
                <p style="font-size: 13px; color: #94a3b8; margin-top: 8px;">Player Mode (Full Screen Racing)</p>
            </div>
            <div class="game-card" onclick="startSlidePuzzleGame()">
                <div class="game-icon">🧩</div>
                <div class="game-title">Slide Puzzle Game</div>
                <p style="font-size: 13px; color: #94a3b8; margin-top: 8px;">3x3 Tile Sliding Challenge (Max 30 Moves)</p>
            </div>
            <div class="game-card" onclick="startMemoryGame()">
                <div class="game-icon">🧠</div>
                <div class="game-title">Memory Matching Game</div>
                <p style="font-size: 13px; color: #94a3b8; margin-top: 8px;">Card Matching Challenge (Max 30 Moves)</p>
            </div>
            <div class="game-card" onclick="startWordEscapeGame()">
                <div class="game-icon">🚪</div>
                <div class="game-title">Word Escape Game</div>
                <p style="font-size: 13px; color: #94a3b8; margin-top: 8px;">Riddle & Door Escape Challenge</p>
            </div>
            <div class="game-card" onclick="startWordSearchGame()">
                <div class="game-icon">🔠</div>
                <div class="game-title">Word Search Crossword</div>
                <p style="font-size: 13px; color: #94a3b8; margin-top: 8px;">Find Hidden Words Puzzle</p>
            </div>
        </div>
    </div>

    <!-- Payment Modal -->
    <div id="pay-modal" class="modal">
        <div class="modal-box" style="max-width: 480px; text-align: center; background: var(--panel-bg); padding: 25px; border-radius: 12px; border: 1px solid #334155;">
            <h3>NayaPay Payment Verification</h3>
            <p id="pay-details" style="color: var(--gold); font-weight: bold;"></p>
            <div class="info-card">
                <p style="margin: 3px 0; color: #94a3b8;">Send Exact Amount via NayaPay / Raast:</p>
                <p style="margin: 5px 0;"><b>Account Title:</b> Muhammad RAFFY UMER</p>
                <p style="margin: 5px 0; color: var(--green);"><b>Account Number:</b> 03250150477</p>
            </div>
            <input type="text" id="deposit-trx" class="form-input" placeholder="Enter Transaction ID (e.g. TRX12345)" maxlength="25">
            <button class="btn" onclick="submitPayment()">Submit for Verification</button>
            <button class="btn close-btn" onclick="closeModal('pay-modal')">Cancel</button>
        </div>
    </div>

    <!-- Status Checking Modal -->
    <div id="status-modal" class="modal">
        <div class="modal-box" style="max-width: 480px; text-align: center; background: var(--panel-bg); padding: 25px; border-radius: 12px; border: 1px solid #334155;">
            <h3>⏳ Verification in Progress</h3>
            <p id="status-text" style="color: var(--gold); margin: 15px 0;">Aapki transaction admin review mein hai. Please wait...</p>
            <button class="btn" style="background: var(--green);" onclick="checkMyPaymentStatus()">Check Approval Status Now</button>
            <button class="btn close-btn" onclick="closeModal('status-modal')">Close</button>
        </div>
    </div>

    <!-- Full Screen Cyber Escape Game Modal -->
    <div id="game-modal" class="modal">
        <div class="game-fullscreen-container">
            <div class="game-top-bar">
                <h3 style="color: var(--accent); margin: 0; font-size: 20px;">⚡ Cyber Escape</h3>
                <button class="btn close-btn" style="width: auto; padding: 6px 15px; margin: 0;" onclick="closeGameModal()">❌ Quit</button>
            </div>
            <canvas id="cyberCanvas" width="600" height="520"></canvas>
            
            <div class="mobile-controls">
                <button class="ctrl-btn" ontouchstart="pressKey('ArrowLeft')" onmousedown="pressKey('ArrowLeft')">◀ LEFT</button>
                <button class="ctrl-btn" ontouchstart="pressKey('ArrowRight')" onmousedown="pressKey('ArrowRight')">RIGHT ▶</button>
            </div>
        </div>
    </div>

    <!-- Full Screen Slide Puzzle Game Modal -->
    <div id="puzzle-modal" class="modal">
        <div class="game-fullscreen-container">
            <div class="game-top-bar">
                <h3 style="color: var(--accent); margin: 0; font-size: 20px;">🧩 Slide Puzzle (Moves Left: <span id="puzzle-moves-left" style="color: var(--gold);">30</span>)</h3>
                <button class="btn close-btn" style="width: auto; padding: 6px 15px; margin: 0;" onclick="closePuzzleModal()">❌ Quit</button>
            </div>
            <canvas id="puzzleCanvas" width="360" height="360"></canvas>
            
            <div style="display: flex; flex-direction: column; align-items: center; margin-top: 15px; gap: 6px;">
                <button class="ctrl-btn" style="padding: 10px 25px;" ontouchstart="triggerPuzzleMove('ArrowUp')" onmousedown="triggerPuzzleMove('ArrowUp')">⬆️ UP</button>
                <div style="display: flex; gap: 30px;">
                    <button class="ctrl-btn" style="padding: 10px 20px;" ontouchstart="triggerPuzzleMove('ArrowLeft')" onmousedown="triggerPuzzleMove('ArrowLeft')">⬅️ LEFT</button>
                    <button class="ctrl-btn" style="padding: 10px 20px;" ontouchstart="triggerPuzzleMove('ArrowRight')" onmousedown="triggerPuzzleMove('ArrowRight')">RIGHT ➡️</button>
                </div>
                <button class="ctrl-btn" style="padding: 10px 25px;" ontouchstart="triggerPuzzleMove('ArrowDown')" onmousedown="triggerPuzzleMove('ArrowDown')">⬇️ DOWN</button>
                <button class="btn-restart" style="margin-top:10px; padding: 8px 20px; background:#2ecc71; border:none; border-radius:20px; color:white; font-weight:bold; cursor:pointer;" onclick="startSlidePuzzleGame()">🔄 New Game & Shuffle</button>
            </div>
        </div>
    </div>

    <!-- Full Screen Memory Matching Game Modal -->
    <div id="memory-modal" class="modal">
        <div class="game-fullscreen-container">
            <div class="game-top-bar">
                <h3 style="color: var(--accent); margin: 0; font-size: 20px;">🧠 Memory Matching Game (Max 30 Moves)</h3>
                <button class="btn close-btn" style="width: auto; padding: 8px 20px; margin: 0;" onclick="closeMemoryModal()">❌ Quit Game</button>
            </div>
            <div class="memory-game-box">
                <div class="memory-stats">
                    <span>Moves Left: <strong id="memory-moves-left" style="color: var(--gold);">30</strong></span>
                    <span>Matches: <strong id="memory-matches">0</strong> / 15</span>
                </div>
                <div class="memory-grid" id="memoryGameGrid"></div>
                <button class="btn-restart" style="margin-top:15px; padding: 8px 20px; background:#2ecc71; border:none; border-radius:20px; color:white; font-weight:bold; cursor:pointer;" onclick="initMemoryGameCards()">🔄 New Game & Shuffle</button>
            </div>
        </div>
    </div>

    <!-- Full Screen Word Escape Game Modal -->
    <div id="word-escape-modal" class="modal">
        <div class="game-fullscreen-container" style="background: linear-gradient(135deg, #0f2027, #203a43, #2c5364);">
            <div class="game-top-bar">
                <h3 style="color: #f39c12; margin: 0; font-size: 20px;">🚪 Word Escape Game</h3>
                <button class="btn close-btn" style="width: auto; padding: 8px 20px; margin: 0;" onclick="closeWordEscapeModal()">❌ Quit Game</button>
            </div>
            <div class="we-container">
                <div class="we-level-indicator" id="we-level-title">Level 1 of 3</div>
                <div class="we-door-status" id="we-door-icon">🔒</div>
                <div class="we-riddle-box" id="we-riddle-text">Loading...</div>
                <div class="we-input-group" id="we-game-controls">
                    <input type="text" id="we-user-answer" placeholder="Type answer..." autocomplete="off">
                    <button class="btn" style="background-color: #e67e22;" onclick="checkWordEscapeAnswer()">Unlock</button>
                </div>
                <div class="we-hint-text" onclick="showWordEscapeHint()">Need a hint?</div>
                <div class="we-message" id="we-message"></div>
            </div>
        </div>
    </div>

    <!-- Full Screen Word Search Game Modal -->
    <div id="word-search-modal" class="modal">
        <div class="game-fullscreen-container" style="background: linear-gradient(135deg, #3a6073, #16222a);">
            <div class="game-top-bar">
                <h3 style="color: #f1c40f; margin: 0; font-size: 20px;">🔠 Word Search Puzzle</h3>
                <button class="btn close-btn" style="width: auto; padding: 8px 20px; margin: 0;" onclick="closeWordSearchModal()">❌ Quit Game</button>
            </div>
            <div class="ws-container">
                <div style="font-size: 13px; color: #bdc3c7; margin-bottom: 15px;">Letters ko select karke hidden words dhoondhein (Horizontal ya Vertical)!</div>
                <div class="ws-grid" id="ws-grid"></div>
                <div style="font-size: 15px; font-weight: bold; margin-bottom: 8px; color: #f39c12;">Words to Find:</div>
                <div class="ws-word-list" id="ws-word-list"></div>
                <div>
                    <button class="btn" style="background-color: #e67e22; width: auto; display: inline-block; padding: 10px 22px; margin-right: 5px;" onclick="checkWordSearchSelection()">Check Word</button>
                    <button class="btn" style="background-color: #7f8c8d; width: auto; display: inline-block; padding: 10px 22px;" onclick="initWordSearchGame()">New Game</button>
                </div>
                <div id="ws-message" style="margin-top: 12px; font-size: 15px; font-weight: bold; min-height: 22px;"></div>
            </div>
        </div>
    </div>

    <!-- Sell FOMO Coins / Withdrawal Modal -->
    <div id="withdraw-modal" class="modal">
        <div class="modal-box" style="max-width: 480px; text-align: center; background: var(--panel-bg); padding: 25px; border-radius: 12px; border: 1px solid #334155;">
            <h3>Sell FOMO Coins (Instant Payout)</h3>
            
            <div style="background: rgba(245, 158, 11, 0.2); border: 1px dashed #f59e0b; padding: 8px 12px; border-radius: 6px; margin: 8px 0; font-size: 13px; color: #fde68a;">
                📢 <b>Minimum withdrawal amount is 110 FOMO coins!</b>
            </div>

            <p style="font-size: 13px; color: #f59e0b; margin: 5px 0;">Rate: <b>1 FOMO Coin = 0.04 PKR</b> (1000 FOMO = 40 PKR)</p>
            <p style="font-size: 12px; color: #ef4444; margin-bottom: 10px;">⚠️ Subscription active honi lazmi hai, warna coins zero ho jayenge!</p>
            
            <input type="number" id="withdraw-fomo-amount" class="form-input" placeholder="Enter FOMO Coins to Sell (Min 110)" oninput="calculatePKR()">
            <p style="font-size: 14px; color: var(--green); margin: 8px 0;">You will get: <strong id="calculated-pkr-display">0</strong> PKR</p>

            <select id="withdraw-method" class="form-select">
                <option value="" disabled selected>Select Wallet</option>
                <option value="NayaPay">NayaPay</option>
                <option value="EasyPaisa">EasyPaisa</option>
                <option value="JazzCash">JazzCash</option>
            </select>
            <input type="text" id="withdraw-title" class="form-input" placeholder="Account Title">
            <input type="text" id="withdraw-acc" class="form-input" placeholder="Account Number">
            <button class="btn" style="background: var(--green);" onclick="submitWithdrawal()">Sell Coins & Request Payout</button>
            <button class="btn close-btn" onclick="closeModal('withdraw-modal')">Cancel</button>
        </div>
    </div>

    <script>
        const API_BASE = window.location.origin;
        let userId = localStorage.getItem('skill_arena_user_id');
        let isLoginMode = false;

        window.addEventListener('DOMContentLoaded', () => {
            const urlParams = new URLSearchParams(window.location.search);
            const refParam = urlParams.get('ref');
            if (refParam) {
                localStorage.setItem('skill_arena_ref', refParam);
            }

            if (userId) {
                document.getElementById('auth-modal').style.display = 'none';
                document.getElementById('my-uid-display').innerText = userId;
                document.getElementById('my-ref-link').value = window.location.origin + "/?ref=" + userId;
                fetchUserData();
            } else {
                document.getElementById('auth-modal').style.display = 'flex';
            }
        });

        function toggleAuthMode() {
            isLoginMode = !isLoginMode;
            document.getElementById('auth-title').innerText = isLoginMode ? "🔑 Login to Skill Arena" : "🔐 Create Your Account";
            document.getElementById('auth-btn').innerText = isLoginMode ? "Login" : "Register & Get Unique ID";
            document.getElementById('auth-switch-text').innerHTML = isLoginMode ? 
                "Account nahi hai? <span style='color: var(--accent); text-decoration: underline;'>Register karein</span>" : 
                "Pehle se account hai? <span style='color: var(--accent); text-decoration: underline;'>Login karein</span>";
        }

        async function handleAuthSubmit() {
            let identifier = document.getElementById('auth-identifier').value.trim();
            let password = document.getElementById('auth-password').value.trim();
            let refCode = localStorage.getItem('skill_arena_ref') || "";

            if (!identifier || !password) {
                alert("❌ Baraye meharbani Email/Mobile aur Password likhein.");
                return;
            }

            let endpoint = isLoginMode ? '/api/login' : '/api/register';
            let payload = isLoginMode ? { identifier, password } : { identifier, password, referrer_id: refCode };

            try {
                let res = await fetch(API_BASE + endpoint, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                let data = await res.json();

                if (data.success) {
                    userId = data.user_id;
                    localStorage.setItem('skill_arena_user_id', userId);
                    alert(data.message);
                    document.getElementById('auth-modal').style.display = 'none';
                    
                    document.getElementById('my-uid-display').innerText = userId;
                    document.getElementById('my-ref-link').value = window.location.origin + "/?ref=" + userId;
                    fetchUserData();
                } else {
                    alert(data.message);
                }
            } catch (err) {
                alert("❌ Server connection error!");
            }
        }

        function copyRefLink() {
            let copyText = document.getElementById("my-ref-link");
            copyText.select();
            copyText.setSelectionRange(0, 99999);
            navigator.clipboard.writeText(copyText.value);
            alert("📋 Referral link copied to clipboard!");
        }

        let activeSeconds = 0;
        let points = 0;
        let timerInterval = null;
        let selectedPlan = null;
        let currentTrxId = null;

        async function fetchUserData() {
            try {
                let res = await fetch(API_BASE + `/api/user-data/${userId}`);
                let data = await res.json();
                if(data.success) {
                    points = data.fomo_coins;
                    document.getElementById('points-display').innerText = points;
                    if (points === 0 && activeSeconds <= 0) {
                        activeSeconds = 0;
                    }
                }
            } catch(e) { console.error(e); }
        }

        function closeModal(id) { document.getElementById(id).style.display = 'none'; }

        function checkActivePass() {
            if (activeSeconds <= 0) {
                alert("🔒 Access Denied! Games khelne ke liye pehle 1 Hour/2 Hours/3 Hours Pass kharidein ya FOMO Coins redeem karein.");
                return false;
            }
            return true;
        }

        function openPayment(hours, price, reward) {
            selectedPlan = { hours, price, reward };
            document.getElementById('pay-details').innerText = `Pay: ${price} PKR | Pass Duration: ${hours} Hour(s)`;
            document.getElementById('pay-modal').style.display = 'flex';
        }

        async function submitPayment() {
            let trxInput = document.getElementById('deposit-trx');
            currentTrxId = trxInput.value.trim().toUpperCase();
            if (currentTrxId.length < 5) { alert("❌ Please enter a valid Transaction ID."); return; }

            try {
                let response = await fetch(API_BASE + '/api/submit-payment', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ 
                        trx_id: currentTrxId,
                        user_id: userId,
                        price: selectedPlan.price,
                        hours: selectedPlan.hours,
                        reward: selectedPlan.reward
                    })
                });
                let data = await response.json();
                if (!response.ok || !data.success) { alert(data.message); return; }

                closeModal('pay-modal');
                trxInput.value = "";
                document.getElementById('status-modal').style.display = 'flex';
            } catch (err) {
                alert("❌ Server connection failed!");
            }
        }

        async function checkMyPaymentStatus() {
            if (!currentTrxId) return;
            try {
                let res = await fetch(API_BASE + `/api/check-status/${currentTrxId}`);
                let data = await res.json();
                if (data.status === 'approved') {
                    alert("🎉 Congratulations! Your payment has been approved by Admin. Pass Activated!");
                    closeModal('status-modal');
                    startSubscription(data.hours);
                    fetchUserData();
                } else if (data.status === 'pending') {
                    alert("⏳ Still pending approval. Please wait for the admin to approve.");
                } else {
                    alert("❌ Transaction not found.");
                }
            } catch (err) {
                alert("❌ Error checking status.");
            }
        }

        async function redeemPointsPass() {
            // CHANGED: 3000 replaced with 500 in frontend validation check alert
            if (points < 500) {
                alert(`❌ Insufficient FOMO Coins! You have ${points} FOMO. You need 500 FOMO Coins to redeem.`);
                return;
            }

            try {
                let res = await fetch(API_BASE + '/api/redeem-pass', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ user_id: userId })
                });
                let data = await res.json();
                if (data.success) {
                    alert(data.message);
                    startSubscription(1);
                    fetchUserData();
                } else {
                    alert(data.message);
                }
            } catch (err) {
                alert("❌ Error connecting to server.");
            }
        }

        function startSubscription(hours) {
            activeSeconds += hours * 3600;
            if (!timerInterval) {
                timerInterval = setInterval(() => {
                    if (activeSeconds > 0) {
                        activeSeconds--;
                        let h = Math.floor(activeSeconds / 3600), m = Math.floor((activeSeconds % 3600) / 60), s = activeSeconds % 60;
                        document.getElementById('timer-display').innerText = `${h}h ${m}m ${s}s`;
                    } else {
                        clearInterval(timerInterval);
                        timerInterval = null;
                        document.getElementById('timer-display').innerText = "Expired";
                        fetchUserData();
                    }
                }, 1000);
            }
        }

        function updatePoints(change) {
            points += change;
            if (points < 0) points = 0;
            document.getElementById('points-display').innerText = points;
        }

        let keysPressed = {};
        window.addEventListener('keydown', e => { 
            keysPressed[e.key] = true; 
            if(["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"," "].includes(e.key)) e.preventDefault(); 
        });
        window.addEventListener('keyup', e => { keysPressed[e.key] = false; });

        function pressKey(keyName) {
            keysPressed[keyName] = true;
            setTimeout(() => { keysPressed[keyName] = false; }, 180);
        }

        let gameAnimId = null;

        function startCyberEscapeGame() {
            if (!checkActivePass()) return;
            document.getElementById('game-modal').style.display = 'flex';
            runCyberEscapeCanvas();
        }

        function closeGameModal() {
            if (gameAnimId) cancelAnimationFrame(gameAnimId);
            document.getElementById('game-modal').style.display = 'none';
        }

        function runCyberEscapeCanvas() {
            const canvas = document.getElementById('cyberCanvas');
            const ctx = canvas.getContext('2d');

            const roadLeft = 80, roadRight = 520, roadWidth = roadRight - roadLeft;
            const LANES = [150, 300, 450];

            let player = { x: LANES[1] - 20, y: 420, w: 40, h: 70 };
            let obstacles = [];
            let spawnTimer = 0;
            let gameScore = 0;
            let roadLineY = 0;
            let isGameOver = false;
            let isWon = false;
            const baseSpeed = 5.5;

            function drawCar(x, y, color, isPlayer) {
                ctx.fillStyle = color;
                ctx.fillRect(x, y, 40, 70);
                ctx.fillStyle = "#141923";
                ctx.fillRect(x + 6, y + 12, 28, 46);
                ctx.fillStyle = "#0a0a0a";
                ctx.fillRect(x - 3, y + 8, 4, 12);
                ctx.fillRect(x + 39, y + 8, 4, 12);
                ctx.fillRect(x - 3, y + 50, 4, 12);
                ctx.fillRect(x + 39, y + 50, 4, 12);
                ctx.fillStyle = isPlayer ? "#fff59d" : "#ff3232";
                if(isPlayer) {
                    ctx.fillRect(x + 5, y + 2, 8, 4);
                    ctx.fillRect(x + 27, y + 2, 8, 4);
                } else {
                    ctx.fillRect(x + 5, y + 64, 8, 4);
                    ctx.fillRect(x + 27, y + 64, 8, 4);
                }
            }

            function loop() {
                if (isGameOver || isWon) return;

                ctx.clearRect(0, 0, canvas.width, canvas.height);

                ctx.fillStyle = "#282c34";
                ctx.fillRect(roadLeft, 0, roadWidth, canvas.height);
                ctx.strokeStyle = "#ffffff";
                ctx.lineWidth = 5;
                ctx.beginPath();
                ctx.moveTo(roadLeft, 0); ctx.lineTo(roadLeft, canvas.height);
                ctx.moveTo(roadRight, 0); ctx.lineTo(roadRight, canvas.height);
                ctx.stroke();

                roadLineY = (roadLineY + 8) % 40;
                ctx.strokeStyle = "#f1c40f";
                ctx.lineWidth = 2;
                for (let y = -40 + roadLineY; y < canvas.height; y += 40) {
                    ctx.beginPath(); ctx.moveTo(225, y); ctx.lineTo(225, y + 20); ctx.stroke();
                    ctx.beginPath(); ctx.moveTo(375, y); ctx.lineTo(375, y + 20); ctx.stroke();
                }

                let pSpeed = 8.0;
                if ((keysPressed["ArrowLeft"] || keysPressed["a"] || keysPressed["A"]) && player.x > roadLeft + 10) player.x -= pSpeed;
                if ((keysPressed["ArrowRight"] || keysPressed["d"] || keysPressed["D"]) && player.x < roadRight - player.w - 10) player.x += pSpeed;

                let speedMultiplier = Math.floor(gameScore / 100) * 0.4;
                let currentTrafficSpeed = baseSpeed + speedMultiplier;

                spawnTimer++;
                if (spawnTimer >= 28) {
                    spawnTimer = 0;
                    let chosenLane = LANES[Math.floor(Math.random() * LANES.length)];
                    let obstacle = { x: chosenLane - 20, y: -90, w: 40, h: 70 };
                    
                    let canSpawn = true;
                    for (let obs of obstacles) {
                        if (Math.abs(obs.y - obstacle.y) < 100) canSpawn = false;
                    }
                    if (canSpawn) obstacles.push(obstacle);
                }

                for (let i = obstacles.length - 1; i >= 0; i--) {
                    let obs = obstacles[i];
                    obs.y += currentTrafficSpeed;

                    if (player.x < obs.x + obs.w && player.x + player.w > obs.x &&
                        player.y < obs.y + obs.h && player.y + player.h > obs.y) {
                        isGameOver = true;
                        updatePoints(-10);
                        alert("💥 CRASH! Traffic collided. -10 FOMO Coins penalty.");
                        closeGameModal();
                        return;
                    }

                    if (obs.y > canvas.height) {
                        obstacles.splice(i, 1);
                        gameScore += 10;
                    }
                }

                if (gameScore >= 1000) {
                    isWon = true;
                    updatePoints(12);
                    alert("🏆 LEGENDARY! Cyber Escape Completed! +12 FOMO Coins awarded.");
                    closeGameModal();
                    return;
                }

                drawCar(player.x, player.y, "#3b82f6", true);
                for (let obs of obstacles) {
                    drawCar(obs.x, obs.y, "#ef4444", false);
                }

                ctx.fillStyle = "#ffffff";
                ctx.font = "bold 16px Arial";
                ctx.fillText(`Score: ${gameScore}`, 15, 25);
                ctx.fillText(`Target: 1000`, 480, 25);

                gameAnimId = requestAnimationFrame(loop);
            }

            loop();
        }

        let puzzleBoard = [1, 2, 3, 4, 5, 6, 7, 8, 0];
        let puzzleMovesLeft = 30;
        let puzzleInitialized = false;

        function startSlidePuzzleGame() {
            if (!checkActivePass()) return;
            puzzleMovesLeft = 30;
            document.getElementById('puzzle-moves-left').innerText = puzzleMovesLeft;
            document.getElementById('puzzle-modal').style.display = 'flex';
            shufflePuzzleBoard();
            runSlidePuzzleCanvas();
        }

        function closePuzzleModal() {
            document.getElementById('puzzle-modal').style.display = 'none';
        }

        function shufflePuzzleBoard() {
            puzzleBoard = [1, 2, 3, 4, 5, 6, 7, 8, 0];
            for (let i = 0; i < 25; i++) {
                let emptyIdx = puzzleBoard.indexOf(0);
                let validMoves = [];
                let row = Math.floor(emptyIdx / 3), col = emptyIdx % 3;
                if (row > 0) validMoves.push(emptyIdx - 3);
                if (row < 2) validMoves.push(emptyIdx + 3);
                if (col > 0) validMoves.push(emptyIdx - 1);
                if (col < 2) validMoves.push(emptyIdx + 1);
                let target = validMoves[Math.floor(Math.random() * validMoves.length)];
                let temp = puzzleBoard[emptyIdx];
                puzzleBoard[emptyIdx] = puzzleBoard[target];
                puzzleBoard[target] = temp;
            }
        }

        function isPuzzleSolved() {
            let winning = [1, 2, 3, 4, 5, 6, 7, 8, 0];
            return puzzleBoard.every((val, idx) => val === winning[idx]);
        }

        function triggerPuzzleMove(directionKey) {
            if (document.getElementById('puzzle-modal').style.display !== 'flex') return;
            if (isPuzzleSolved() || puzzleMovesLeft <= 0) return;

            let emptyIdx = puzzleBoard.indexOf(0);
            let row = Math.floor(emptyIdx / 3), col = emptyIdx % 3;
            let targetIdx = null;

            if (directionKey === 'ArrowUp' && row < 2) targetIdx = emptyIdx + 3;
            else if (directionKey === 'ArrowDown' && row > 0) targetIdx = emptyIdx - 3;
            else if (directionKey === 'ArrowLeft' && col < 2) targetIdx = emptyIdx + 1;
            else if (directionKey === 'ArrowRight' && col > 0) targetIdx = emptyIdx - 1;

            if (targetIdx !== null) {
                let temp = puzzleBoard[emptyIdx];
                puzzleBoard[emptyIdx] = puzzleBoard[targetIdx];
                puzzleBoard[targetIdx] = temp;
                
                puzzleMovesLeft--;
                document.getElementById('puzzle-moves-left').innerText = puzzleMovesLeft;

                runSlidePuzzleCanvas();

                if (isPuzzleSolved()) {
                    updatePoints(12);
                    alert("🏆 AMAZING! Slide Puzzle Solved! +12 FOMO Coins awarded.");
                } else if (puzzleMovesLeft <= 0) {
                    updatePoints(-12);
                    alert("❌ Moves Finished! Puzzle unsolved. -12 FOMO Coins penalty.");
                    closePuzzleModal();
                }
            }
        }

        function runSlidePuzzleCanvas() {
            const canvas = document.getElementById('puzzleCanvas');
            if(!canvas) return;
            const ctx = canvas.getContext('2d');
            const tileSize = 360 / 3;

            ctx.fillStyle = "#1e1e1e";
            ctx.fillRect(0, 0, 360, 360);

            for (let i = 0; i < puzzleBoard.length; i++) {
                let val = puzzleBoard[i];
                let r = Math.floor(i / 3);
                let c = i % 3;
                let x = c * tileSize;
                let y = r * tileSize;

                if (val === 0) {
                    ctx.fillStyle = "#2c3e50";
                    ctx.fillRect(x, y, tileSize, tileSize);
                } else {
                    ctx.fillStyle = "#3498db";
                    ctx.fillRect(x + 3, y + 3, tileSize - 6, tileSize - 6);
                    ctx.strokeStyle = "#141414";
                    ctx.lineWidth = 3;
                    ctx.strokeRect(x + 3, y + 3, tileSize - 6, tileSize - 6);

                    ctx.fillStyle = "#ffffff";
                    ctx.font = "bold 45px Arial";
                    ctx.textAlign = "center";
                    ctx.textBaseline = "middle";
                    ctx.fillText(val, x + tileSize / 2, y + tileSize / 2);
                }
            }

            if (isPuzzleSolved()) {
                ctx.fillStyle = "rgba(0, 0, 0, 0.75)";
                ctx.fillRect(0, 0, 360, 360);
                ctx.fillStyle = "#2ecc71";
                ctx.font = "bold 35px Arial";
                ctx.textAlign = "center";
                ctx.textBaseline = "middle";
                ctx.fillText("YOU WIN! 🎉", 180, 180);
            }

            if (!puzzleInitialized) {
                puzzleInitialized = true;
                window.addEventListener('keydown', e => {
                    if (document.getElementById('puzzle-modal').style.display !== 'flex') return;
                    if (e.key === 'r' || e.key === 'R') {
                        startSlidePuzzleGame();
                        return;
                    }
                    if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) {
                        triggerPuzzleMove(e.key);
                    }
                });
            }
        }

        const emojis = ['🐶', '🐱', '🦊', '🐼', '🐨', '🦁', '🐯', '🐰', '🐵', '🐸', '🦄', '🐲', '🐙', '🦉', '🦋'];
        let mFirstCard = null;
        let mSecondCard = null;
        let mLockBoard = false;
        let memoryMovesLeft = 30;
        let mMatches = 0;

        function startMemoryGame() {
            if (!checkActivePass()) return;
            document.getElementById('memory-modal').style.display = 'flex';
            initMemoryGameCards();
        }

        function closeMemoryModal() {
            document.getElementById('memory-modal').style.display = 'none';
        }

        function initMemoryGameCards() {
            let cardsArray = [...emojis, ...emojis];
            cardsArray.sort(() => Math.random() - 0.5);

            const grid = document.getElementById('memoryGameGrid');
            const movesDisplay = document.getElementById('memory-moves-left');
            const matchesDisplay = document.getElementById('memory-matches');

            grid.innerHTML = '';
            mFirstCard = null;
            mSecondCard = null;
            mLockBoard = false;
            memoryMovesLeft = 30;
            mMatches = 0;
            movesDisplay.innerText = memoryMovesLeft;
            matchesDisplay.innerText = mMatches;

            cardsArray.forEach((emoji) => {
                const card = document.createElement('div');
                card.classList.add('m-card');
                card.dataset.emoji = emoji;

                card.innerHTML = `
                    <div class="m-card-face m-card-back">❓</div>
                    <div class="m-card-face m-card-front">${emoji}</div>
                `;

                card.addEventListener('click', flipMemoryCard);
                grid.appendChild(card);
            });
        }

        function flipMemoryCard() {
            if (mLockBoard || memoryMovesLeft <= 0) return;
            if (this === mFirstCard) return;
            if (this.classList.contains('flip')) return;

            this.classList.add('flip');

            if (!mFirstCard) {
                mFirstCard = this;
                return;
            }

            mSecondCard = this;
            memoryMovesLeft--;
            document.getElementById('memory-moves-left').innerText = memoryMovesLeft;

            let isMatch = mFirstCard.dataset.emoji === mSecondCard.dataset.emoji;
            if (isMatch) {
                mFirstCard.removeEventListener('click', flipMemoryCard);
                mSecondCard.removeEventListener('click', flipMemoryCard);
                mMatches++;
                document.getElementById('memory-matches').innerText = mMatches;
                mFirstCard = null;
                mSecondCard = null;
                mLockBoard = false;

                if (mMatches === emojis.length) {
                    setTimeout(() => {
                        updatePoints(15);
                        alert(`Congratulations! Aap ne memory game jeet li! +15 FOMO Coins 🎉`);
                        closeMemoryModal();
                    }, 400);
                }
            } else {
                mLockBoard = true;
                setTimeout(() => {
                    mFirstCard.classList.remove('flip');
                    mSecondCard.classList.remove('flip');
                    mFirstCard = null;
                    mSecondCard = null;
                    mLockBoard = false;

                    if (memoryMovesLeft <= 0 && mMatches < emojis.length) {
                        updatePoints(-12);
                        alert("❌ Moves Finished! Memory game failed. -12 FOMO Coins penalty.");
                        closeMemoryModal();
                    }
                }, 1000);
            }
        }

        const allRiddles = [
            { riddle: "🔍 **Riddle:** Main aisi cheez hoon jo bina pair ke chalti hoon aur kabhi wapas nahi murti. Main kya hoon?", answer: "TIME", hint: "Hint: Isse koi nahi rok sakta (Ghadi se juda hai)." },
            { riddle: "🔍 **Riddle:** Mere paas gardan hai lekin sar nahi hai. Main kya hoon?", answer: "BOTTLE", hint: "Hint: Isme paani ya cold drink rakhi jati hai." },
            { riddle: "🔍 **Riddle:** Jitna zyada aap isko saaf karte hain, yeh utna hi ganda ho jata hai. Yeh kya hai?", answer: "WATER", hint: "Hint: Hum isse nahate aur pite hain." },
            { riddle: "🔍 **Riddle:** Aisi kaun si cheez hai jo samandar mein paida hoti hai aur ghar mein aate hi gayab ho jati hai?", answer: "SALT", hint: "Hint: Khane mein iske bina maza nahi aata (Namak)." },
            { riddle: "🔍 **Riddle:** Aisi kaun si cheez hai jiske paas ek aankh hai lekin woh dekh nahi sakti?", answer: "NEEDLE", hint: "Hint: Kapde silne ke kaam aati hai (Sui)." },
            { riddle: "🔍 **Riddle:** Woh kya hai jo sooraj ki roshni mein toh hoti hai par andhere mein gayab ho jati hai?", answer: "SHADOW", hint: "Hint: Chalte waqt yeh aapke peeche ya aage hoti hai (Parchai)." },
            { riddle: "🔍 **Riddle:** Main din mein kayi baar ghumta hoon lekin apni jagah se ek inch bhi nahi hilta. Main kya hoon?", answer: "CLOCK", hint: "Hint: Diwar par tangi hoti hai time batane ke liye." },
            { riddle: "🔍 **Riddle:** Agar aap mere paas aayenge toh main wahi wapas kahunga jo aap kahenge. Main kaun hoon?", answer: "ECHO", hint: "Hint: Pahadi ilaqon mein yeh aawaz wapas ghoonjti hai." }
        ];

        let weActiveLevels = [];
        let weCurrentLevel = 0;

        function startWordEscapeGame() {
            if (!checkActivePass()) return;
            document.getElementById('word-escape-modal').style.display = 'flex';
            initWordEscapeGame();
        }

        function closeWordEscapeModal() {
            document.getElementById('word-escape-modal').style.display = 'none';
        }

        function initWordEscapeGame() {
            let shuffled = [...allRiddles].sort(() => Math.random() - 0.5);
            weActiveLevels = shuffled.slice(0, 3);
            weCurrentLevel = 0;
            loadWordEscapeLevel();
        }

        function loadWordEscapeLevel() {
            const levelTitle = document.getElementById('we-level-title');
            const doorIcon = document.getElementById('we-door-icon');
            const riddleText = document.getElementById('we-riddle-text');
            const userAnswer = document.getElementById('we-user-answer');
            const message = document.getElementById('we-message');
            const gameControls = document.getElementById('we-game-controls');
            const hintBtn = document.querySelector('.we-hint-text');

            if (weCurrentLevel < weActiveLevels.length) {
                levelTitle.innerText = `Level ${weCurrentLevel + 1} of ${weActiveLevels.length}`;
                riddleText.innerHTML = weActiveLevels[weCurrentLevel].riddle;
                userAnswer.value = '';
                message.innerText = '';
                doorIcon.innerText = '🔒';
                gameControls.style.display = 'flex';
                hintBtn.style.display = 'block';
            } else {
                levelTitle.innerText = "VICTORY! 🎉";
                doorIcon.innerText = '🔓';
                riddleText.innerHTML = "🎉 **Mubarak ho!** Aap ne saari random paheliyan hal karke kamre se safalta se escape kar liya hai!";
                gameControls.style.display = 'none';
                hintBtn.style.display = 'none';
                updatePoints(12);
            }
        }

        function checkWordEscapeAnswer() {
            const userAnswer = document.getElementById('we-user-answer');
            const message = document.getElementById('we-message');
            const doorIcon = document.getElementById('we-door-icon');

            let userVal = userAnswer.value.trim().toUpperCase();
            let correctVal = weActiveLevels[weCurrentLevel].answer;

            if (userVal === correctVal) {
                doorIcon.innerText = '🔓';
                message.style.color = '#2ecc71';
                message.innerText = "Correct! Door khul gaya! Next level par chalte hain... ✨";
                weCurrentLevel++;
                setTimeout(loadWordEscapeLevel, 1500);
            } else {
                message.style.color = '#e74c3c';
                message.innerText = "Galat jawab! -10 FOMO Coins penalty. ❌";
                updatePoints(-10);
                userAnswer.classList.add('shake');
                setTimeout(() => userAnswer.classList.remove('shake'), 400);
            }
        }

        function showWordEscapeHint() {
            const message = document.getElementById('we-message');
            message.style.color = '#3498db';
            message.innerText = weActiveLevels[weCurrentLevel].hint;
        }

        const masterWordBank = [
            "PYTHON", "JAVA", "CODE", "GAME", "LOGIC", "PUZZLE", 
            "TIME", "WATER", "SPACE", "APPLE", "TIGER", "HOUSE", 
            "CHAIR", "TABLE", "MUSIC", "PLANT", "LIGHT", "CLOUD"
        ];

        const WS_GRID_SIZE = 8;
        let wsCurrentWords = [];
        let wsGrid = [];
        let wsSelectedCells = [];
        let wsFoundCount = 0;

        function startWordSearchGame() {
            if (!checkActivePass()) return;
            document.getElementById('word-search-modal').style.display = 'flex';
            initWordSearchGame();
        }

        function closeWordSearchModal() {
            document.getElementById('word-search-modal').style.display = 'none';
        }

        function initWordSearchGame() {
            const messageElement = document.getElementById('ws-message');
            messageElement.innerText = "";
            wsSelectedCells = [];
            wsFoundCount = 0;

            let shuffledMaster = [...masterWordBank].sort(() => Math.random() - 0.5);
            wsCurrentWords = shuffledMaster.slice(0, 6);

            wsGrid = Array(WS_GRID_SIZE).fill(null).map(() => Array(WS_GRID_SIZE).fill(''));

            wsCurrentWords.forEach(word => {
                let placed = false;
                let safetyCounter = 0;
                while (!placed && safetyCounter < 100) {
                    safetyCounter++;
                    let direction = Math.random() < 0.5 ? 'H' : 'V';
                    let row = Math.floor(Math.random() * WS_GRID_SIZE);
                    let col = Math.floor(Math.random() * WS_GRID_SIZE);

                    if (direction === 'H' && col + word.length <= WS_GRID_SIZE) {
                        let canPlace = true;
                        for (let i = 0; i < word.length; i++) {
                            if (wsGrid[row][col + i] !== '' && wsGrid[row][col + i] !== word[i]) {
                                canPlace = false;
                            }
                        }
                        if (canPlace) {
                            for (let i = 0; i < word.length; i++) {
                                wsGrid[row][col + i] = word[i];
                            }
                            placed = true;
                        }
                    } else if (direction === 'V' && row + word.length <= WS_GRID_SIZE) {
                        let canPlace = true;
                        for (let i = 0; i < word.length; i++) {
                            if (wsGrid[row + i][col] !== '' && wsGrid[row + i][col] !== word[i]) {
                                canPlace = false;
                            }
                        }
                        if (canPlace) {
                            for (let i = 0; i < word.length; i++) {
                                wsGrid[row + i][col] = word[i];
                            }
                            placed = true;
                        }
                    }
                }
            });

            const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
            for (let r = 0; r < WS_GRID_SIZE; r++) {
                for (let c = 0; c < WS_GRID_SIZE; c++) {
                    if (wsGrid[r][c] === '') {
                        wsGrid[r][c] = alphabet[Math.floor(Math.random() * alphabet.length)];
                    }
                }
            }

            renderWordSearchGrid();
            renderWordSearchList();
        }

        function renderWordSearchGrid() {
            const gridElement = document.getElementById('ws-grid');
            gridElement.innerHTML = '';
            for (let r = 0; r < WS_GRID_SIZE; r++) {
                for (let c = 0; c < WS_GRID_SIZE; c++) {
                    const cell = document.createElement('div');
                    cell.classList.add('ws-cell');
                    cell.dataset.row = r;
                    cell.dataset.col = c;
                    cell.innerText = wsGrid[r][c];
                    cell.addEventListener('click', () => toggleWordSearchCell(cell, r, c));
                    gridElement.appendChild(cell);
                }
            }
        }

        function renderWordSearchList() {
            const wordListElement = document.getElementById('ws-word-list');
            wordListElement.innerHTML = '';
            wsCurrentWords.forEach(word => {
                const tag = document.createElement('div');
                tag.classList.add('ws-word-tag');
                tag.id = `ws-tag-${word}`;
                tag.innerText = word;
                wordListElement.appendChild(tag);
            });
        }

        function toggleWordSearchCell(cell, r, c) {
            if (cell.classList.contains('found')) return;

            let index = wsSelectedCells.findIndex(item => item.r === r && item.c === c);
            if (index > -1) {
                wsSelectedCells.splice(index, 1);
                cell.classList.remove('selected');
            } else {
                wsSelectedCells.push({r, c, letter: wsGrid[r][c]});
                cell.classList.add('selected');
            }
        }

        function checkWordSearchSelection() {
            const messageElement = document.getElementById('ws-message');
            if (wsSelectedCells.length === 0) return;

            let formedWord = wsSelectedCells.map(item => item.letter).join('');
            let reversedWord = formedWord.split('').reverse().join('');

            let matchedWord = null;
            if (wsCurrentWords.includes(formedWord)) {
                matchedWord = formedWord;
            } else if (wsCurrentWords.includes(reversedWord)) {
                matchedWord = reversedWord;
            }

            if (matchedWord && !document.getElementById(`ws-tag-${matchedWord}`).classList.contains('completed')) {
                document.getElementById(`ws-tag-${matchedWord}`).classList.add('completed');
                wsSelectedCells.forEach(item => {
                    let cellElem = document.querySelector(`#ws-grid [data-row='${item.r}'][data-col='${item.c}']`);
                    cellElem.classList.remove('selected');
                    cellElem.classList.add('found');
                });
                
                wsFoundCount++;
                wsSelectedCells = [];
                messageElement.style.color = "#2ecc71";
                messageElement.innerText = `Sahi jawab! "${matchedWord}" mil gaya! 🎉`;

                if (wsFoundCount === wsCurrentWords.length) {
                    messageElement.innerText = "Zabardast! Aap ne saare words dhoond liye! 🏆";
                    updatePoints(12);
                    alert("🏆 Word Search Completed! +12 FOMO Coins awarded.");
                }
            } else {
                messageElement.style.color = "#e74c3c";
                messageElement.innerText = "Galat selection! -10 FOMO Coins penalty. ❌";
                updatePoints(-10);
                wsSelectedCells.forEach(item => {
                    let cellElem = document.querySelector(`#ws-grid [data-row='${item.r}'][data-col='${item.c}']`);
                    cellElem.classList.remove('selected');
                });
                wsSelectedCells = [];
            }
        }

        document.addEventListener("keypress", function(event) {
            if (event.key === "Enter" && document.getElementById('word-escape-modal').style.display === 'flex') {
                checkWordEscapeAnswer();
            }
        });

        function openWithdrawModal() {
            document.getElementById('withdraw-fomo-amount').value = '';
            document.getElementById('calculated-pkr-display').innerText = '0';
            document.getElementById('withdraw-modal').style.display = 'flex';
        }

        function calculatePKR() {
            let fomoVal = parseInt(document.getElementById('withdraw-fomo-amount').value) || 0;
            let pkrVal = fomoVal * 0.04;
            document.getElementById('calculated-pkr-display').innerText = pkrVal.toFixed(2);
        }

        async function submitWithdrawal() {
            let fomoCoins = document.getElementById('withdraw-fomo-amount').value;
            let method = document.getElementById('withdraw-method').value;
            let title = document.getElementById('withdraw-title').value.trim();
            let acc = document.getElementById('withdraw-acc').value.trim();

            if (!fomoCoins || parseInt(fomoCoins) < 110) {
                alert("❌ Kam az kam 110 FOMO coins enter karein.");
                return;
            }
            if (!method || title.length < 3 || acc.length < 5) {
                alert("❌ Please provide valid wallet and account details.");
                return;
            }
            
            try {
                let response = await fetch(API_BASE + '/api/submit-withdrawal', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ user_id: userId, method, title, acc, fomo_coins: fomoCoins })
                });
                let data = await response.json();
                if(data.success) {
                    alert(data.message);
                    closeModal('withdraw-modal');
                    fetchUserData();
                } else {
                    alert(data.message);
                    fetchUserData();
                }
            } catch (err) {
                alert("❌ Server connection error!");
            }
        }
    </script>
</body>
</html>
"""
    return render_template_string(html_content)

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=True)