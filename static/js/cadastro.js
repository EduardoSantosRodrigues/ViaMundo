
document.addEventListener("DOMContentLoaded", () => {

    const formulario = document.getElementById("form-cadastro");

    formulario.addEventListener("submit", (evento) => {

        const senha = document.getElementById("senha").value;
        const confirmarSenha = document.getElementById("confirmar-senha").value;

        if (senha.length < 8) {
            evento.preventDefault();
            alert("A senha precisa ter pelo menos 8 caracteres!");
            return;
        }

        if (senha !== confirmarSenha) {
            evento.preventDefault();
            alert("As senhas não coincidem!");
        }

    });

});
