import re
import os
import json
import html
import pandas as pd
import gspread
import smtplib
import time

from google import genai
from google.oauth2.service_account import Credentials
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timedelta


# =========================
# 🤖 GEMINI AI FUNCTION
# =========================

def generate_ai_insights(financial_summary):

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        return "AI insights unavailable: API key not configured."

    prompt = f"""
    You are a practical personal finance analyst.

    Analyze this monthly financial summary:

    {financial_summary}

    Provide these sections:

    1. Financial Performance
    2. Spending Patterns
    3. Areas That Need Attention
    4. Practical Recommendations
    5. Savings Improvement Tips

    Use only the figures provided.
    Do not invent missing information.
    Keep recommendations realistic and concise.

    Compare the current month with the previous month.

    Identify increases and decreases in income, expenses and savings.

    Explain what these changes mean.

    Do not assume that increased spending is necessarily negative.

    If previous-month data is unavailable, clearly state that a comparison cannot be made.
    """

    try:
        client = genai.Client(api_key=api_key)

        for attempt in range(1, 4):

            try:
                print(f"Gemini request attempt {attempt}...")

                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt
                )

                return response.text or "No AI insights generated."

            except Exception as error:

                error_message = str(error)

                if "503" in error_message or "UNAVAILABLE" in error_message:

                    if attempt < 3:
                        wait_time = 2 ** attempt

                        print(
                            f"Gemini temporarily unavailable. "
                            f"Retrying in {wait_time} seconds..."
                        )

                        time.sleep(wait_time)
                    else:
                        print("Gemini unavailable after 3 attempts.")

                else:
                    print(f"Gemini AI error: {error}")
                    break

    except Exception as error:
        print(f"Gemini connection error: {error}")

    return (
        "AI analysis is temporarily unavailable. "
        "Your regular financial report is still available."
    )


# =========================
# 📝 MARKDOWN TO HTML
# =========================

def markdown_to_html(text):

    lines = text.splitlines()
    output = []
    in_list = False

    for line in lines:
        line = line.strip()

        if not line:
            if in_list:
                output.append("</ul>")
                in_list = False
            continue

        if line.startswith("### "):
            if in_list:
                output.append("</ul>")
                in_list = False
            output.append(f"<h4>{html.escape(line[4:])}</h4>")

        elif line.startswith("## "):
            if in_list:
                output.append("</ul>")
                in_list = False
            output.append(f"<h3>{html.escape(line[3:])}</h3>")

        elif line.startswith("# "):
            if in_list:
                output.append("</ul>")
                in_list = False
            output.append(f"<h2>{html.escape(line[2:])}</h2>")

        elif line.startswith(("- ", "* ", "• ")):
            if not in_list:
                output.append("<ul>")
                in_list = True

            content = html.escape(line[2:])
            content = re.sub(
                r"\*\*(.*?)\*\*",
                r"<strong>\1</strong>",
                content
            )
            output.append(f"<li>{content}</li>")

        else:
            if in_list:
                output.append("</ul>")
                in_list = False

            content = html.escape(line)
            content = re.sub(
                r"\*\*(.*?)\*\*",
                r"<strong>\1</strong>",
                content
            )
            output.append(f"<p>{content}</p>")

    if in_list:
        output.append("</ul>")

    return "\n".join(output)


# =========================
# 📅 RUN ONLY LAST DAY
# =========================

today = datetime.utcnow()
tomorrow = today + timedelta(days=1)

manual_run = (
    os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch"
)

if manual_run:
    print("Manual run detected → Running report immediately")

elif tomorrow.month != today.month:
    print("Today is last day of month → Running report")

else:
    print("Not last day of month → Skipping scheduled report")
    exit()


# =========================
# 🔐 LOAD GOOGLE CREDENTIALS
# =========================

creds_dict = json.loads(os.getenv("GOOGLE_CREDENTIALS"))

scope = [
    "https://www.googleapis.com/auth/spreadsheets.readonly"
]

creds = Credentials.from_service_account_info(
    creds_dict,
    scopes=scope
)

client = gspread.authorize(creds)


# =========================
# 📊 LOAD GOOGLE SHEET
# =========================

SHEET_ID = "1Mzybgh1NZ6jOrQHCzmA4ZZNn2BuImAHV9WAD2s4Dq-8"

sheet = client.open_by_key(SHEET_ID).worksheet("Transactions")

all_values = sheet.get_all_values()

if not all_values:
    print("Sheet is empty")
    exit()

headers = all_values[0]
data_rows = all_values[1:]

# Fix empty or duplicate headers
cleaned_headers = []
seen = {}

for i, h in enumerate(headers):

    name = h.strip() if h.strip() else f"Unnamed_{i}"

    if name in seen:
        seen[name] += 1
        name = f"{name}_{seen[name]}"
    else:
        seen[name] = 0

    cleaned_headers.append(name)

df = pd.DataFrame(data_rows, columns=cleaned_headers)

df.columns = df.columns.str.strip()

# =========================
# 🧹 CLEAN DATA
# =========================

df["Category"] = (
    df["Category"].astype(str).str.strip().str.title()
)

df["Segment"] = (
    df["Segment"].astype(str).str.strip().str.title()
)

df["Amount"] = pd.to_numeric(
    df["Amount"], errors="coerce"
)

df["Date"] = pd.to_datetime(
    df["Date"], errors="coerce"
)

# Remove rows without valid dates or amounts
df = df.dropna(subset=["Date", "Amount"])


# =========================
# 📆 FILTER CURRENT MONTH
# =========================

current_date = pd.Timestamp.now()

current_month_num = current_date.month
current_year = current_date.year

current_month_name = current_date.strftime("%B")

current_month = df[
    (df["Date"].dt.month == current_month_num) &
    (df["Date"].dt.year == current_year)
]

print(f"Data for {current_month_name} {current_year}:")
print(current_month.head())


# =========================
# 💰 FINANCIAL CALCULATIONS
# =========================

income = current_month[
    current_month["Category"] == "Income"
]["Amount"].sum()

# Preserved your original category spelling: Expense
expenses = current_month[
    current_month["Category"] == "Expense"
]["Amount"].sum()

savings = current_month[
    current_month["Segment"] == "Savings"
]["Amount"].sum()

top_spending = (
    current_month[
        current_month["Category"] == "Expense"
    ]
    .groupby("Segment")["Amount"]
    .sum()
    .sort_values(ascending=False)
)

# =========================
# 📊 MONTH-TO-MONTH COMPARISON
# =========================

previous_month_date = current_date - pd.DateOffset(months=1)

previous_month_name = previous_month_date.strftime("%B")

previous_month = df[
    (df["Date"].dt.month == previous_month_date.month) &
    (df["Date"].dt.year == previous_month_date.year)
]

previous_income = previous_month[
    previous_month["Category"] == "Income"
]["Amount"].sum()

previous_expenses = previous_month[
    previous_month["Category"] == "Expense"
]["Amount"].sum()

previous_savings = previous_month[
    previous_month["Segment"] == "Savings"
]["Amount"].sum()

previous_top_spending = (
    previous_month[
        previous_month["Category"] == "Expense"
    ]
    .groupby("Segment")["Amount"]
    .sum()
    .sort_values(ascending=False)
)


# Calculate percentage changes safely

def calculate_change(current, previous):

    difference = current - previous

    if previous == 0:
        percentage = None
    else:
        percentage = (difference / abs(previous)) * 100

    return difference, percentage


income_change, income_change_pct = calculate_change(
    income, previous_income
)

expense_change, expense_change_pct = calculate_change(
    expenses, previous_expenses
)

savings_change, savings_change_pct = calculate_change(
    savings, previous_savings
)


print("Month-to-month comparison completed.")

# =========================
# 🧠 RULE-BASED SMART INSIGHTS
# =========================

def generate_smart_insight():

    insight = ""

    if income == 0:
        return "No income recorded this month."

    if expenses > income:
        insight += "⚠️ Your expenses exceed your income.<br>"
    else:
        insight += "✅ You are spending within your income.<br>"

    if savings > 0:
        insight += f"💰 You saved ₦{savings:,.0f} this month.<br>"
    else:
        insight += "⚠️ No savings recorded.<br>"

    if not top_spending.empty:

        top_category = top_spending.idxmax()

        insight += (
            f"📊 Highest spending: {html.escape(str(top_category))}.<br>"
        )

        insight += "💡 Try reviewing spending in this category."

    else:
        insight += "No expense data available."

    return insight


insight = generate_smart_insight()


# =========================
# 🤖 GENERATE AI FINANCIAL ANALYSIS
# =========================

top_spending_summary = (
    top_spending.head(5).to_string()
    if not top_spending.empty
    else "No expense data available."
)

financial_summary = f"""
CURRENT MONTH: {current_month_name} {current_year}

Income: NGN {income:,.2f}
Expenses: NGN {expenses:,.2f}
Savings: NGN {savings:,.2f}

Top Spending Categories:
{top_spending_summary}

PREVIOUS MONTH: {previous_month_name} {previous_month_date.year}

Income: NGN {previous_income:,.2f}
Expenses: NGN {previous_expenses:,.2f}
Savings: NGN {previous_savings:,.2f}

MONTH-TO-MONTH CHANGES:

Income Change: NGN {income_change:,.2f}
Income Percentage Change: {
    f"{income_change_pct:.2f}%" if income_change_pct is not None
    else "No previous-month baseline"
}

Expense Change: NGN {expense_change:,.2f}
Expense Percentage Change: {
    f"{expense_change_pct:.2f}%" if expense_change_pct is not None
    else "No previous-month baseline"
}

Savings Change: NGN {savings_change:,.2f}
Savings Percentage Change: {
    f"{savings_change_pct:.2f}%" if savings_change_pct is not None
    else "No previous-month baseline"
}
"""

print("Generating AI financial insights...")

ai_insights = generate_ai_insights(financial_summary)

print("AI analysis completed.")


# Safely format AI output for HTML email
ai_insights_html = markdown_to_html(ai_insights)


# =========================
# 📧 BUILD EMAIL
# =========================

html_content = f"""
<div style="font-family:Arial; padding:20px; color:#333;">

    <h2>📊 Monthly Finance Report</h2>

    <p><b>Month:</b> {current_month_name} {current_year}</p>

    <p><b>Income:</b> ₦{income:,.0f}</p>

    <p><b>Expenses:</b> ₦{expenses:,.0f}</p>

    <p><b>Savings:</b> ₦{savings:,.0f}</p>

    <h3>📈 Top Spending</h3>

    <pre>{html.escape(top_spending_summary)}</pre>

    <div style="
        background:#f5f7fa;
        padding:15px;
        border-radius:8px;
        margin-top:20px;
    ">

        <h3>🧠 Financial Insights</h3>

        <p>{insight}</p>

    </div>

    <div style="
        background:#eef6ff;
        padding:15px;
        border-radius:8px;
        margin-top:20px;
    ">

        <h3>🤖 AI Financial Analysis</h3>

        <p>{ai_insights_html}</p>

    </div>

    <hr>

    <p style="font-size:12px; color:#777;">
        Generated automatically by Finance AI Bot.
    </p>

</div>
"""


# =========================
# 📤 SEND EMAIL
# =========================

EMAIL = os.getenv("EMAIL")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")

recipients = [
    address.strip()
    for address in os.getenv("RECIPIENTS", "").split(",")
    if address.strip()
]

msg = MIMEMultipart("alternative")

msg["Subject"] = "Monthly Finance Report"
msg["From"] = f"Finance AI Bot <{EMAIL}>"
msg["To"] = ", ".join(recipients)

msg.attach(MIMEText(html_content, "html"))

try:

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:

        server.login(EMAIL, EMAIL_PASSWORD)

        server.sendmail(
            EMAIL,
            recipients,
            msg.as_string()
        )

    print("✅ Email sent successfully!")

except Exception as e:

    print(f"❌ Email failed: {e}")
