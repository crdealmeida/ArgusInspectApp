// Comportamentos leves das telas (sem dependências além do Bootstrap).
document.addEventListener("DOMContentLoaded", () => {
  // Cadastro de módulo: linguagem de padrão mainframe usa nome em maiúsculas; a plataforma sugerida vem da linguagem.
  const linguagem = document.getElementById("id_linguagem");
  const nome = document.getElementById("id_nome");
  const plataforma = document.getElementById("id_plataforma");
  if (linguagem && nome && plataforma) {
    // As regras vêm da linguagem escolhida (data-mainframe / data-plataforma), cadastradas na Administração.
    const opcao = () => linguagem.options[linguagem.selectedIndex];
    const mainframe = () => !!opcao() && opcao().dataset.mainframe === "1";
    const aplicar = () => {
      if (mainframe()) {
        nome.value = nome.value.toUpperCase();
        nome.maxLength = 8;
      } else {
        nome.maxLength = 60;
      }
      if (opcao() && !plataforma.value && opcao().dataset.plataforma) plataforma.value = opcao().dataset.plataforma;
    };
    linguagem.addEventListener("change", aplicar);
    nome.addEventListener("input", () => { if (mainframe()) nome.value = nome.value.toUpperCase().replace(/\s/g, ""); });
    aplicar();
  }
});
