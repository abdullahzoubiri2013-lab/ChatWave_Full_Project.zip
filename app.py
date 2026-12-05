import os
from datetime import datetime, timezone

from flask import Flask, render_template, redirect, url_for, request, flash, abort
from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    login_required, current_user
)
from flask_socketio import SocketIO, emit, join_room
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "dev-only-change-this-secret-before-deployment"
)
app.config["SQLALCHEMY_DATABASE_URI"] = (
    "sqlite:///" + os.path.join(app.instance_path, "chatwave.db")
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "يرجى تسجيل الدخول أولاً."
login_manager.login_message_category = "info"

socketio = SocketIO(app, cors_allowed_origins=[])


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(24), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Conversation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user1_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    user2_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (
        db.UniqueConstraint("user1_id", "user2_id", name="unique_direct_conversation"),
    )


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey("conversation.id"), nullable=False, index=True
    )
    sender_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    body = db.Column(db.String(2000), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def get_or_create_conversation(a_id, b_id):
    low, high = sorted((a_id, b_id))
    conversation = Conversation.query.filter_by(
        user1_id=low, user2_id=high
    ).first()
    if conversation is None:
        conversation = Conversation(user1_id=low, user2_id=high)
        db.session.add(conversation)
        db.session.commit()
    return conversation


def user_is_member(conversation, user_id):
    return user_id in (conversation.user1_id, conversation.user2_id)


@app.route("/")
@login_required
def home():
    users = User.query.filter(User.id != current_user.id).order_by(User.username.asc()).all()
    return render_template("home.html", users=users)


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not (3 <= len(username) <= 24):
            flash("اسم المستخدم يجب أن يكون بين 3 و24 حرفاً.", "error")
        elif not username.replace("_", "").isalnum():
            flash("استخدم الحروف والأرقام والشرطة السفلية فقط في اسم المستخدم.", "error")
        elif len(password) < 8:
            flash("كلمة المرور يجب أن تتكون من 8 أحرف على الأقل.", "error")
        elif User.query.filter_by(username=username).first():
            flash("اسم المستخدم مستخدم بالفعل.", "error")
        else:
            user = User(username=username)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash("تم إنشاء حسابك بنجاح.", "success")
            return redirect(url_for("home"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for("home"))

        flash("اسم المستخدم أو كلمة المرور غير صحيحين.", "error")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/chat/<int:other_user_id>")
@login_required
def chat(other_user_id):
    other_user = db.session.get(User, other_user_id)
    if other_user is None or other_user.id == current_user.id:
        abort(404)

    conversation = get_or_create_conversation(current_user.id, other_user.id)
    messages = (
        Message.query.filter_by(conversation_id=conversation.id)
        .order_by(Message.created_at.asc())
        .limit(300)
        .all()
    )
    users = User.query.filter(User.id != current_user.id).order_by(User.username.asc()).all()
    return render_template(
        "chat.html",
        users=users,
        other_user=other_user,
        conversation=conversation,
        messages=messages,
    )


@socketio.on("join_conversation")
def on_join_conversation(data):
    if not current_user.is_authenticated:
        emit("chat_error", {"message": "يجب تسجيل الدخول."})
        return

    try:
        conversation_id = int(data.get("conversation_id"))
    except (TypeError, ValueError, AttributeError):
        emit("chat_error", {"message": "معرّف المحادثة غير صالح."})
        return

    conversation = db.session.get(Conversation, conversation_id)
    if conversation is None or not user_is_member(conversation, current_user.id):
        emit("chat_error", {"message": "لا تملك صلاحية دخول هذه المحادثة."})
        return

    join_room(f"conversation_{conversation_id}")


@socketio.on("send_message")
def on_send_message(data):
    if not current_user.is_authenticated:
        emit("chat_error", {"message": "انتهت جلسة الدخول. سجّل الدخول مجدداً."})
        return

    try:
        conversation_id = int(data.get("conversation_id"))
        body = str(data.get("body", "")).strip()
    except (TypeError, ValueError, AttributeError):
        emit("chat_error", {"message": "بيانات الرسالة غير صالحة."})
        return

    conversation = db.session.get(Conversation, conversation_id)
    if conversation is None or not user_is_member(conversation, current_user.id):
        emit("chat_error", {"message": "لا تملك صلاحية إرسال رسالة هنا."})
        return

    if not body:
        return
    if len(body) > 2000:
        emit("chat_error", {"message": "الرسالة طويلة جداً (الحد 2000 حرف)."})
        return

    message = Message(
        conversation_id=conversation_id,
        sender_id=current_user.id,
        body=body,
    )
    db.session.add(message)
    db.session.commit()

    emit(
        "new_message",
        {
            "id": message.id,
            "sender_id": current_user.id,
            "sender": current_user.username,
            "body": message.body,
            "created_at": message.created_at.strftime("%H:%M"),
        },
        to=f"conversation_{conversation_id}",
    )


@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404


with app.app_context():
    db.create_all()


if __name__ == "__main__":
    socketio.run(app, host="127.0.0.1", port=5000, debug=True)
