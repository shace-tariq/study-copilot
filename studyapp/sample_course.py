"""The demo course: original lecture notes on machine learning, with a ready-made deck and quiz.

The deck and quiz are hand-written, so the demo works before any AI key is set. A test runs them
through the same source check as generated items.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

COURSE = "Intro to Machine Learning"
FILENAME = "intro_to_ml.pdf"

PAGES = [
    ("What machine learning is",
     "Machine learning is the study of programs that improve at a task by looking at examples instead of following "
     "rules written by hand. A spam filter is the classic case. Nobody can list every phrase a spammer will use, but "
     "it is easy to collect emails that people have already marked as spam. In supervised learning every training "
     "example comes with the right answer, called a label. When the label is a category, such as spam or not spam, "
     "the task is classification. When the label is a number, such as a house price, the task is regression. In "
     "unsupervised learning there are no labels, and the program looks for structure on its own, for example by "
     "grouping similar customers. In reinforcement learning an agent acts, receives rewards or penalties, and learns "
     "which actions pay off over time. Most business applications today are supervised, because labels turn a vague "
     "goal into something you can measure."),
    ("Data and the three splits",
     "A model is only useful if it works on data it has never seen. To estimate that, we divide the data into three "
     "parts. The training set is used to fit the model. The validation set is used to choose between models and "
     "settings. The test set is used once, at the very end, to report the final result. If you look at the test set "
     "while making decisions, the reported score becomes too optimistic, because you have tuned to it without "
     "noticing. A common starting point is 80 percent training, 10 percent validation and 10 percent test. Data "
     "leakage happens when information that would not be available at prediction time slips into training. Typical "
     "causes are duplicate rows that land in two splits, and scaling features with statistics computed on the whole "
     "dataset. With time-ordered data, never split at random: train on the past and test on the future."),
    ("Linear and logistic regression",
     "Linear regression predicts a number as a weighted sum of the features plus a constant called the bias. Training "
     "finds the weights that make the mean squared error as small as possible. Squaring the errors means that one "
     "large mistake costs more than several small ones, so the method is sensitive to outliers. Logistic regression "
     "is used for classification despite its name. It computes the same weighted sum and passes it through the "
     "sigmoid function, which squeezes any number into the range from 0 to 1, so the output can be read as a "
     "probability. The usual decision threshold is 0.5, but it should move when one kind of mistake is more costly "
     "than the other. Both models are fast, easy to explain, and a sensible baseline before trying anything larger."),
    ("Gradient descent",
     "Gradient descent is how most models are trained. The gradient of the loss points in the direction in which the "
     "loss grows fastest, so we take a small step in the opposite direction and repeat. The size of the step is set "
     "by the learning rate. If the learning rate is too high, the loss jumps around or even grows. If it is too low, "
     "training is stable but painfully slow. Computing the gradient on the full dataset for every step is expensive, "
     "so in practice we use mini-batches, typically between 32 and 512 examples. The noise this adds is not only a "
     "cost: it can help the model escape poor flat regions. One full pass over the training data is called an epoch. "
     "Features on very different scales make the loss surface long and narrow, which is why we standardise features "
     "before training with gradient descent."),
    ("Overfitting and regularisation",
     "A model overfits when it memorises the training data, including its noise, instead of the pattern behind it. The "
     "sign is a large gap: training error keeps falling while validation error starts to rise. A model underfits when "
     "it is too simple, and then both errors stay high. High bias goes with underfitting and high variance goes with "
     "overfitting. More training data is the most reliable cure for overfitting. When more data is not available, we "
     "use regularisation. L2 regularisation adds the sum of squared weights to the loss, which keeps all weights "
     "small. L1 regularisation adds the sum of absolute weights and pushes some of them to exactly zero, so it also "
     "selects features. Early stopping ends training when the validation error has not improved for a set number of "
     "epochs. Dropout, used in neural networks, switches off a random share of units at each training step."),
    ("Measuring a classifier",
     "Accuracy is the share of predictions that are right, and it misleads when classes are unbalanced. If 1 percent "
     "of transactions are fraud, a model that always says no fraud is 99 percent accurate and completely useless. "
     "Precision asks: of the cases we flagged, how many were real? Recall asks: of the real cases, how many did we "
     "flag? Raising the decision threshold usually raises precision and lowers recall. For cancer screening we "
     "prefer high recall, because a missed case is worse than a second check. For a spam filter we prefer high "
     "precision, because losing a real email is worse than seeing one advert. The F1 score is the harmonic mean of "
     "precision and recall, so it is high only when both are high. Macro-F1 averages the F1 of each class equally, "
     "which stops a large class from hiding poor results on a small one."),
    ("Decision trees and ensembles",
     "A decision tree asks a sequence of yes or no questions about the features and gives a prediction at each leaf. "
     "At every node it picks the question that makes the two groups as pure as possible. Trees need no feature "
     "scaling and are easy to read, but a deep tree overfits badly. Ensembles fix this by combining many trees. A "
     "random forest trains each tree on a random sample of the rows and considers a random subset of the features at "
     "each split, then averages the results. Because the trees make different mistakes, averaging reduces variance. "
     "Gradient boosting works differently: it builds trees one after another, and each new tree is fitted to the "
     "errors left by the previous ones. Boosting often wins on tables of data, but it needs more careful tuning, "
     "since adding too many trees eventually overfits."),
    ("Neural networks",
     "A neural network is a stack of layers. Each unit computes a weighted sum of its inputs and applies a non-linear "
     "activation function. Without the activation, any stack of layers would collapse into a single linear model. The "
     "most common activation is ReLU, which returns zero for negative inputs and leaves positive inputs unchanged. "
     "Backpropagation applies the chain rule from the last layer to the first to get the gradient for every weight. "
     "In very deep networks the gradients can shrink towards zero on the way back, which is called the vanishing "
     "gradient problem; ReLU and residual connections both reduce it. Transfer learning starts from a network "
     "trained on a large general dataset and fine-tunes it on a small specific one, which is why useful text and "
     "image models can be built with only a few thousand labelled examples."),
]


def _c(front, back, page, quote):
    return {"front": front, "back": back, "source": FILENAME, "page": page, "quote": quote}


CARDS = [
    _c("What separates classification from regression?", "The label: a category for classification, a number for regression.", 1,
       "When the label is a category, such as spam or not spam, the task is classification."),
    _c("How often should the test set be used?", "Once, at the very end, to report the final result.", 2,
       "The test set is used once, at the very end, to report the final result."),
    _c("What is data leakage?", "Information that wouldn't be available at prediction time slips into training.", 2,
       "Data leakage happens when information that would not be available at prediction time slips into training."),
    _c("Why is linear regression sensitive to outliers?", "Errors are squared, so one large mistake costs more than several small ones.", 3,
       "one large mistake costs more than several small ones"),
    _c("What does the sigmoid function do in logistic regression?", "Squeezes any number into 0 to 1, so the output reads as a probability.", 3,
       "squeezes any number into the range from 0 to 1"),
    _c("What happens if the learning rate is too high?", "The loss jumps around or even grows.", 4,
       "If the learning rate is too high, the loss jumps around or even grows."),
    _c("What is an epoch?", "One full pass over the training data.", 4,
       "One full pass over the training data is called an epoch."),
    _c("How do you recognise overfitting from the error curves?", "Training error keeps falling while validation error starts to rise.", 5,
       "training error keeps falling while validation error starts to rise"),
    _c("Why does L1 regularisation also select features?", "It pushes some weights to exactly zero.", 5,
       "pushes some of them to exactly zero, so it also selects features"),
    _c("Precision answers which question?", "Of the cases we flagged, how many were real?", 6,
       "of the cases we flagged, how many were real?"),
    _c("Why does averaging the trees in a random forest help?", "The trees make different mistakes, so averaging reduces variance.", 7,
       "Because the trees make different mistakes, averaging reduces variance."),
    _c("What would a neural network be without activation functions?", "A single linear model, however many layers it has.", 8,
       "any stack of layers would collapse into a single linear model"),
]


def _q(type_, question, options, answer, explanation, page, quote):
    return {"type": type_, "question": question, "options": options, "answer": answer, "explanation": explanation,
            "source": FILENAME, "page": page, "quote": quote}


QUIZ_TITLE = "Checkpoint: from data to trees"
QUIZ = [
    _q("mcq", "You scale all features using the mean of the whole dataset, then split it. What went wrong?",
       ["The learning rate is now too high", "Test data influenced training", "The classes became unbalanced",
        "The model can only underfit"],
       "Test data influenced training",
       "The mean was computed with test rows included, so training saw information it shouldn't have.", 2,
       "scaling features with statistics computed on the whole dataset"),
    _q("mcq", "A fraud model is 99% accurate on data with 1% fraud. What can you conclude?",
       ["It finds nearly all fraud", "It has high precision", "Very little: always saying no fraud scores the same",
        "It is overfitting"],
       "Very little: always saying no fraud scores the same",
       "With unbalanced classes, accuracy mostly measures the size of the large class.", 6,
       "a model that always says no fraud is 99 percent accurate and completely useless"),
    _q("mcq", "Which change usually raises precision and lowers recall?",
       ["Raising the decision threshold", "Adding more training epochs", "Lowering the decision threshold",
        "Using a smaller mini-batch"],
       "Raising the decision threshold",
       "A higher threshold flags fewer cases, so the flagged ones are more often right but more are missed.", 6,
       "Raising the decision threshold usually raises precision and lowers recall."),
    _q("mcq", "How does gradient boosting build its trees?",
       ["In parallel, each on a random sample of rows", "One after another, each fitted to the remaining errors",
        "As one deep tree that is pruned later", "By averaging a set of linear models"],
       "One after another, each fitted to the remaining errors",
       "Random forests train independent trees; boosting makes each tree correct the ones before it.", 7,
       "each new tree is fitted to the errors left by the previous ones"),
    _q("short", "Why should you standardise features before training with gradient descent?", [],
       "Features on very different scales make the loss surface long and narrow, which makes gradient descent slow or unstable.",
       "A round loss surface lets one learning rate suit every direction.", 4,
       "Features on very different scales make the loss surface long and narrow"),
]


def build_pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        for n, (title, body) in enumerate(PAGES, 1):
            page = doc.new_page()
            page.insert_text((64, 84), title, fontsize=20, fontname="hebo", color=(0.10, 0.25, 0.30))
            left = page.insert_textbox((64, 112, 531, 700), body, fontsize=12, fontname="helv", lineheight=1.55)
            assert left >= 0, f"page {n} overflows"
            page.insert_text((64, 790), f"{COURSE}  |  lecture notes  |  page {n}", fontsize=9, color=(0.4, 0.4, 0.4))
        doc.save(path)
    return path
