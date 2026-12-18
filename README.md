# text-judge

A plugin for [Claude Code](https://claude.com/product/claude-code),
[GitHub Copilot CLI](https://docs.github.com/en/copilot/concepts/copilot-surfaces/copilot-cli)
and [opencode](https://opencode.ai) that classifies text with the small model
of the host it is installed in. *In development: nothing is implemented yet.*

The classifier is a language model acting as a judge. The classes are described
in a rubric, the rubric is written as a prompt in several formulations, each
text is labelled by a majority vote among them, and the proportion of texts on
which the formulations agree is reported as the measure of reliability.

Three modes are planned:

1. **Without a training set.** The rubric comes from the description of the
   classes.
2. **With a training set.** The prompt is optimised against the training set:
   a capable model reads the errors of the small one and rewrites the rubric.
3. **With StackBoW.** A [StackBoW](https://github.com/INGEOTEC/EvoMSA)
   classifier trained on the training set labels every text first, and the
   language model refines its output.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
