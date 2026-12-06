from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import InputRequired, Email, Length, EqualTo


class RegisterForm(FlaskForm):
    email = StringField('Email', validators=[
        InputRequired(message='Please enter your email.'),
        Email(message='Please enter a valid email address.'),
        Length(max=120)],
        description='Your school email address')
    password = PasswordField('Password', validators=[
        InputRequired(message='Please enter a password.'),
        Length(min=8, max=64, message='Password must be 8 to 64 characters.')])
    confirm = PasswordField('Confirm password', validators=[
        InputRequired(message='Please confirm your password.'),
        EqualTo('password', message='Passwords must match.')])
    submit = SubmitField('Create account')


class LoginForm(FlaskForm):
    email = StringField('Email', validators=[
        InputRequired(message='Please enter your email.'),
        Email(message='Please enter a valid email address.')])
    password = PasswordField('Password', validators=[
        InputRequired(message='Please enter your password.')])
    submit = SubmitField('Sign in')
