
import os
import csv
import io
from datetime import date, datetime
from decimal import Decimal
from flask_wtf.csrf import CSRFProtect

csrf = CSRFProtect(app)

from flask import (
    Flask, render_template, request,
    redirect, url_for, flash, Response
)
from flask_sqlalchemy import SQLAlchemy
from flask_login import (
    LoginManager, UserMixin, login_user,
    logout_user, login_required, current_user
)
from flask_bcrypt import Bcrypt
from dotenv import load_dotenv
from sqlalchemy import func, extract

load_dotenv()

app = Flask(__name__)

app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "development-key")

database_url = os.getenv("DATABASE_URL", "sqlite:///expenses.db")

# Render PostgreSQL URLs may use postgres://
if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql://", 1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
bcrypt = Bcrypt(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"


# ---------------- DATABASE MODELS ----------------

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)

    transactions = db.relationship(
        "Transaction", backref="user",
        lazy=True, cascade="all, delete-orphan"
    )

    budgets = db.relationship(
        "Budget", backref="user",
        lazy=True, cascade="all, delete-orphan"
    )


class Transaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=False
    )

    title = db.Column(db.String(150), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    category = db.Column(db.String(50), nullable=False)
    transaction_type = db.Column(db.String(20), nullable=False)
    transaction_date = db.Column(db.Date, nullable=False)
    note = db.Column(db.String(300))


class Budget(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=False
    )

    amount = db.Column(db.Numeric(12, 2), nullable=False)
    month = db.Column(db.String(7), nullable=False)

    __table_args__ = (
        db.UniqueConstraint("user_id", "month"),
    )


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ---------------- HOME ----------------

@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


# ---------------- REGISTER ----------------

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("Please fill in all fields.", "danger")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "danger")
            return redirect(url_for("register"))

        if User.query.filter_by(email=email).first():
            flash("Email already registered.", "danger")
            return redirect(url_for("register"))

        hashed_password = bcrypt.generate_password_hash(
            password
        ).decode("utf-8")

        user = User(
            name=name,
            email=email,
            password=hashed_password
        )

        db.session.add(user)
        db.session.commit()

        flash("Registration successful. Please login.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


# ---------------- LOGIN ----------------

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()

        if user and bcrypt.check_password_hash(
            user.password, password
        ):
            login_user(user)
            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


# ---------------- LOGOUT ----------------

@app.route("/logout")
@login_required
def logout():

    logout_user()
    flash("Logged out successfully.", "success")

    return redirect(url_for("login"))


# ---------------- DASHBOARD ----------------

@app.route("/dashboard")
@login_required
def dashboard():

    today = date.today()

    transactions = Transaction.query.filter_by(
        user_id=current_user.id
    ).all()

    income = sum(
        (t.amount for t in transactions
         if t.transaction_type == "Income"),
        Decimal("0.00")
    )

    expense = sum(
        (t.amount for t in transactions
         if t.transaction_type == "Expense"),
        Decimal("0.00")
    )

    month_transactions = Transaction.query.filter(
        Transaction.user_id == current_user.id,
        extract("month", Transaction.transaction_date) == today.month,
        extract("year", Transaction.transaction_date) == today.year
    ).all()

    monthly_income = sum(
        (t.amount for t in month_transactions
         if t.transaction_type == "Income"),
        Decimal("0.00")
    )

    monthly_expense = sum(
        (t.amount for t in month_transactions
         if t.transaction_type == "Expense"),
        Decimal("0.00")
    )

    recent = Transaction.query.filter_by(
        user_id=current_user.id
    ).order_by(
        Transaction.transaction_date.desc(),
        Transaction.id.desc()
    ).limit(5).all()

    budget = Budget.query.filter_by(
        user_id=current_user.id,
        month=today.strftime("%Y-%m")
    ).first()

    budget_limit = budget.amount if budget else Decimal("0.00")

    budget_percentage = (
        min(float(monthly_expense / budget_limit * 100), 100)
        if budget_limit > 0 else 0
    )

    category_data = db.session.query(
        Transaction.category,
        func.sum(Transaction.amount)
    ).filter(
        Transaction.user_id == current_user.id,
        Transaction.transaction_type == "Expense",
        extract("month", Transaction.transaction_date) == today.month,
        extract("year", Transaction.transaction_date) == today.year
    ).group_by(Transaction.category).all()

    chart_labels = [item[0] for item in category_data]
    chart_values = [float(item[1]) for item in category_data]

    return render_template(
        "dashboard.html",
        income=income,
        expense=expense,
        balance=income - expense,
        monthly_income=monthly_income,
        monthly_expense=monthly_expense,
        recent=recent,
        budget_limit=budget_limit,
        budget_percentage=budget_percentage,
        chart_labels=chart_labels,
        chart_values=chart_values
    )


# ---------------- ADD TRANSACTION ----------------

@app.route("/add", methods=["GET", "POST"])
@login_required
def add_transaction():

    if request.method == "POST":

        title = request.form.get("title", "").strip()
        amount_text = request.form.get("amount", "").strip()
        category = request.form.get("category", "")
        transaction_type = request.form.get("transaction_type", "")
        transaction_date = request.form.get("transaction_date", "")
        note = request.form.get("note", "").strip()

        try:
            amount = Decimal(amount_text)

            if not amount.is_finite() or amount <= 0 or amount > Decimal("9999999999.99"):
                raise ValueError()

            parsed_date = datetime.strptime(
                transaction_date, "%Y-%m-%d"
            ).date()

        except (ValueError, ArithmeticError):
            flash("Enter a valid positive amount and date.", "danger")
            return redirect(url_for("add_transaction"))

        if (
            not title or len(title) > 150
            or category not in [
                "Food", "Travel", "Shopping", "Bills",
                "Education", "Health", "Entertainment",
                "Salary", "Business", "Other"
            ]
            or transaction_type not in ["Income", "Expense"]
        ):
            flash("Please enter valid transaction details.", "danger")
            return redirect(url_for("add_transaction"))

        if parsed_date > date.today():
            flash("Future transaction dates are not allowed.", "danger")
            return redirect(url_for("add_transaction"))

        transaction = Transaction(
            user_id=current_user.id,
            title=title,
            amount=amount,
            category=category,
            transaction_type=transaction_type,
            transaction_date=parsed_date,
            note=note
        )

        db.session.add(transaction)
        db.session.commit()

        flash("Transaction added successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("add_transaction.html")


# ---------------- TRANSACTION HISTORY ----------------

@app.route("/transactions")
@login_required
def transactions():

    selected_type = request.args.get("type", "")
    selected_category = request.args.get("category", "")

    query = Transaction.query.filter_by(
        user_id=current_user.id
    )

    if selected_type in ["Income", "Expense"]:
        query = query.filter_by(transaction_type=selected_type)

    if selected_category:
        query = query.filter_by(category=selected_category)

    records = query.order_by(
        Transaction.transaction_date.desc(),
        Transaction.id.desc()
    ).all()

    return render_template(
        "transactions.html",
        transactions=records
    )


# ---------------- DELETE TRANSACTION ----------------

@app.route("/delete/<int:id>", methods=["POST"])
@login_required
def delete_transaction(id):

    transaction = Transaction.query.filter_by(
        id=id,
        user_id=current_user.id
    ).first_or_404()

    db.session.delete(transaction)
    db.session.commit()

    flash("Transaction deleted.", "success")
    return redirect(url_for("transactions"))


# ---------------- MONTHLY BUDGET ----------------

@app.route("/budget", methods=["GET", "POST"])
@login_required
def budget():

    month = date.today().strftime("%Y-%m")

    if request.method == "POST":

        try:
            amount = Decimal(request.form.get("amount", ""))

            if not amount.is_finite() or amount <= 0:
                raise ValueError()

        except (ValueError, ArithmeticError):
            flash("Enter a valid positive budget.", "danger")
            return redirect(url_for("budget"))

        existing = Budget.query.filter_by(
            user_id=current_user.id,
            month=month
        ).first()

        if existing:
            existing.amount = amount
        else:
            db.session.add(Budget(
                user_id=current_user.id,
                amount=amount,
                month=month
            ))

        db.session.commit()

        flash("Monthly budget saved.", "success")
        return redirect(url_for("budget"))

    current_budget = Budget.query.filter_by(
        user_id=current_user.id,
        month=month
    ).first()

    expenses = db.session.query(
        func.coalesce(func.sum(Transaction.amount), 0)
    ).filter(
        Transaction.user_id == current_user.id,
        Transaction.transaction_type == "Expense",
        extract("month", Transaction.transaction_date) == date.today().month,
        extract("year", Transaction.transaction_date) == date.today().year
    ).scalar()

    return render_template(
        "budget.html",
        budget=current_budget,
        expenses=expenses,
        remaining=(
            current_budget.amount - expenses
            if current_budget else Decimal("0.00")
        )
    )


# ---------------- EXPORT CSV ----------------

@app.route("/export")
@login_required
def export():

    records = Transaction.query.filter_by(
        user_id=current_user.id
    ).order_by(Transaction.transaction_date.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "Title", "Amount", "Category",
        "Type", "Date", "Note"
    ])

    for t in records:
        writer.writerow([
            t.title, t.amount, t.category,
            t.transaction_type, t.transaction_date, t.note
        ])

    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition":
            "attachment; filename=expense_report.csv"
        }
    )


# ---------------- DATABASE INITIALIZATION ----------------

with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run(debug=True)
