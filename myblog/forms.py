from django import forms
from .models import Comment


class CommentForm(forms.ModelForm):
    name = forms.CharField(
        widget=forms.TextInput(attrs={
            "id": "name",
            "required": True,
            "placeholder": "Enter your name",
            "class": "form-control"
        }),
        label="Name *"
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={
            "id": "email",
            "required": True,
            "placeholder": "Enter your email",
            "class": "form-control"
        }),
        label="Email *"
    )
    comment = forms.CharField(
        widget=forms.Textarea(attrs={
            "id": "comment",
            "required": True,
            "placeholder": "Write your comment here...",
            "class": "form-control",
            "rows": 4
        }),
        label="Comment *"
    )

    class Meta:
        model = Comment
        fields = ["name", "email", "comment"]
