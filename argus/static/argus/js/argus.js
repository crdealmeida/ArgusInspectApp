// Comportamentos leves das telas (sem dependências além do Bootstrap).
document.addEventListener("DOMContentLoaded", () => {
  // Cadastro de módulo: mainframe usa nome em maiúsculas e plataforma Alta sugerida.
  const linguagem = document.getElementById("id_linguagem");
  const nome = document.getElementById("id_nome");
  const plataforma = document.getElementById("id_plataforma");
  if (linguagem && nome && plataforma) {
    const mainframe = () => ["COBOL", "NATURAL", "JCL"].includes(linguagem.value);
    const aplicar = () => {
      if (mainframe()) {
        nome.value = nome.value.toUpperCase();
        nome.maxLength = 8;
        if (!plataforma.value) plataforma.value = "ALTA";
      } else {
        nome.maxLength = 60;
      }
    };
    linguagem.addEventListener("change", aplicar);
    nome.addEventListener("input", () => { if (mainframe()) nome.value = nome.value.toUpperCase().replace(/\s/g, ""); });
    aplicar();
  }
});
