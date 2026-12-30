from django import forms


class GradeForm(forms.Form):
    score = forms.DecimalField(label="分数（满分100）", min_value=0, max_value=100, max_digits=5, decimal_places=2,
                               widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}))
    comment = forms.CharField(label="评语", required=False, max_length=4000,
                              widget=forms.Textarea(attrs={"class": "form-control", "rows": 5}))


class AppealForm(forms.Form):
    reason = forms.CharField(label="申诉理由", max_length=2000,
                             widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))


class ReplyForm(forms.Form):
    decision = forms.ChoiceField(required=False, choices=[("keep", "维持原成绩"), ("adjust", "修改成绩"), ("makeup", "允许补交")])
    new_score = forms.DecimalField(required=False, min_value=0, max_value=100, max_digits=5, decimal_places=2)
    due = forms.DateTimeField(required=False)

    reply = forms.CharField(label="处理回复", max_length=2000,
                            widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))
