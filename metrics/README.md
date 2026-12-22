# Métrica de acoplamento

`coupling.py` mede cada módulo de `app/helpdesk/` e grava `results/<nome>.csv` e `results/<nome>.svg` ao lado do script. Usa só a biblioteca padrão (Python 3.9 ou mais novo).

```
python3 metrics/coupling.py app/helpdesk main

git worktree add ../v1 v1-coupled
python3 metrics/coupling.py ../v1/app/helpdesk v1-coupled

python3 -m unittest discover -s metrics
```

`--output <pasta>` grava em outro lugar. A pasta medida precisa ser a do pacote `helpdesk`; qualquer outra é recusada.

## Leitura da régua onde ela é omissa

- D é calculado com A e I exatos; só o valor final é arredondado. Empates vão para o par, como no `round` do Python (0,125 vira 0,12).
- A zona de dor também é avaliada com os valores exatos.
- Um import que só chega a um `__init__.py` não conta, mesmo que ele reexporte algo de um componente. Os imports escritos dentro de um `__init__.py` também não contam. O script avisa em stderr quando um componente faz um import desses; para a dependência contar, importe do módulo que define o nome.
- Todo comando `import` conta, inclusive dentro de função ou de `TYPE_CHECKING`. Carga dinâmica (`importlib`) não conta.
- Um componente que importa a si mesmo não gera dependência.
- Classe abstrata é a que tem `typing.Protocol` ou `abc.ABC` entre as bases diretas, com ou sem alias ou parâmetro genérico. Quem herda de uma porta é implementação. `metaclass=ABCMeta` e `typing_extensions.Protocol` não contam.
- O total de classes inclui as aninhadas e as definidas dentro de funções.
