library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity sha256_round is
    port (
        a_i, b_i, c_i, d_i : in unsigned(31 downto 0);
        e_i, f_i, g_i, h_i : in unsigned(31 downto 0);
        k_i, w_i : in unsigned(31 downto 0);
        a_o, b_o, c_o, d_o : out unsigned(31 downto 0);
        e_o, f_o, g_o, h_o : out unsigned(31 downto 0)
    );
end entity;

architecture rtl of sha256_round is
    signal sigma_a, sigma_e, choose, majority, t1, t2 : unsigned(31 downto 0);
begin
    sigma_a <= rotate_right(a_i, 2) xor rotate_right(a_i, 13)
               xor rotate_right(a_i, 22);
    sigma_e <= rotate_right(e_i, 6) xor rotate_right(e_i, 11)
               xor rotate_right(e_i, 25);
    choose <= (e_i and f_i) xor ((not e_i) and g_i);
    majority <= (a_i and b_i) xor (a_i and c_i) xor (b_i and c_i);
    t1 <= h_i + sigma_e + choose + k_i + w_i;
    t2 <= sigma_a + majority;

    a_o <= t1 + t2;
    b_o <= a_i;
    c_o <= b_i;
    d_o <= c_i;
    e_o <= d_i + t1;
    f_o <= e_i;
    g_o <= f_i;
    h_o <= g_i;
end architecture;