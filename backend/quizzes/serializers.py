from rest_framework import serializers
from .models import Quiz, Question, QuestionOption, QuizAttempt, UserAnswer, QuizGenerationRequest


class QuestionOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuestionOption
        fields = ('id', 'option_text', 'order')


class QuestionOptionWithAnswerSerializer(serializers.ModelSerializer):
    """Includes is_correct - only used after attempt is submitted."""
    class Meta:
        model = QuestionOption
        fields = ('id', 'option_text', 'is_correct', 'order')


class QuestionSerializer(serializers.ModelSerializer):
    options = QuestionOptionSerializer(many=True, read_only=True)

    class Meta:
        model = Question
        fields = ('id', 'question_text', 'question_type', 'points', 'order', 'options')


class QuestionWithAnswerSerializer(serializers.ModelSerializer):
    options = QuestionOptionWithAnswerSerializer(many=True, read_only=True)

    class Meta:
        model = Question
        fields = ('id', 'question_text', 'question_type', 'points', 'order', 'explanation', 'options')


class QuestionCreateSerializer(serializers.ModelSerializer):
    options = serializers.ListField(child=serializers.DictField(), write_only=True)

    class Meta:
        model = Question
        fields = ('question_text', 'question_type', 'points', 'explanation', 'order', 'options')

    def validate_options(self, options):
        if len(options) < 2:
            raise serializers.ValidationError("At least 2 options are required.")
        correct = [o for o in options if o.get('is_correct')]
        if len(correct) != 1:
            raise serializers.ValidationError("Exactly one option must be marked as correct.")
        return options

    def create(self, validated_data):
        options_data = validated_data.pop('options')
        question = Question.objects.create(**validated_data)
        for i, opt in enumerate(options_data):
            QuestionOption.objects.create(
                question=question,
                option_text=opt['text'],
                is_correct=opt.get('is_correct', False),
                order=i
            )
        return question


class QuizListSerializer(serializers.ModelSerializer):
    question_count = serializers.IntegerField(read_only=True)
    created_by_username = serializers.CharField(source='created_by.username', read_only=True)

    class Meta:
        model = Quiz
        fields = ('id', 'title', 'topic', 'difficulty', 'status', 'question_count',
                  'time_limit_minutes', 'pass_percentage', 'is_ai_generated',
                  'created_by_username', 'tags', 'created_at')


class QuizDetailSerializer(serializers.ModelSerializer):
    questions = QuestionSerializer(many=True, read_only=True)
    question_count = serializers.IntegerField(read_only=True)
    total_points = serializers.IntegerField(read_only=True)
    created_by_username = serializers.CharField(source='created_by.username', read_only=True)

    class Meta:
        model = Quiz
        fields = ('id', 'title', 'description', 'topic', 'difficulty', 'status',
                  'questions', 'question_count', 'total_points', 'time_limit_minutes',
                  'pass_percentage', 'is_ai_generated', 'created_by_username', 'tags',
                  'created_at', 'updated_at')


class QuizCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Quiz
        fields = ('title', 'description', 'topic', 'difficulty', 'time_limit_minutes',
                  'pass_percentage', 'tags', 'status')

    def create(self, validated_data):
        validated_data['created_by'] = self.context['request'].user
        return super().create(validated_data)


class UserAnswerSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserAnswer
        fields = ('question', 'selected_option', 'text_answer')


class SubmitAnswerSerializer(serializers.Serializer):
    question_id = serializers.IntegerField()
    selected_option_id = serializers.IntegerField(required=False, allow_null=True)
    text_answer = serializers.CharField(required=False, allow_blank=True)


class AttemptResultSerializer(serializers.ModelSerializer):
    quiz_title = serializers.CharField(source='quiz.title', read_only=True)
    answers = serializers.SerializerMethodField()

    class Meta:
        model = QuizAttempt
        fields = ('id', 'quiz', 'quiz_title', 'status', 'score', 'percentage',
                  'passed', 'time_taken_seconds', 'started_at', 'completed_at', 'answers')

    def get_answers(self, obj):
        answers = obj.answers.select_related('question', 'selected_option')
        result = []
        for answer in answers:
            result.append({
                'question_id': answer.question_id,
                'question_text': answer.question.question_text,
                'selected_option_id': answer.selected_option_id,
                'is_correct': answer.is_correct,
                'points_earned': answer.points_earned,
                'explanation': answer.question.explanation,
                'correct_option': QuestionOptionWithAnswerSerializer(
                    answer.question.options.filter(is_correct=True).first()
                ).data if answer.question.options.filter(is_correct=True).exists() else None
            })
        return result


class AttemptListSerializer(serializers.ModelSerializer):
    quiz_title = serializers.CharField(source='quiz.title', read_only=True)
    quiz_topic = serializers.CharField(source='quiz.topic', read_only=True)

    class Meta:
        model = QuizAttempt
        fields = ('id', 'quiz', 'quiz_title', 'quiz_topic', 'status', 'score',
                  'percentage', 'passed', 'time_taken_seconds', 'started_at', 'completed_at')


class QuizGenerationRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuizGenerationRequest
        fields = ('id', 'topic', 'num_questions', 'difficulty', 'additional_instructions',
                  'status', 'generated_quiz', 'error_message', 'created_at', 'completed_at')
        read_only_fields = ('id', 'status', 'generated_quiz', 'error_message', 'created_at', 'completed_at')

    def validate_num_questions(self, value):
        if value < 1 or value > 20:
            raise serializers.ValidationError("Number of questions must be between 1 and 20.")
        return value
