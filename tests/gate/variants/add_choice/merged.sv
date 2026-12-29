module add_choice (
    input logic [31:0] a, b, c, d,
    input logic s,
    output logic [31:0] y
);
    logic [31:0] p, q;
    always_comb begin
        p = ({32{s}} & a) | ({32{!s}} & c);
        q = ({32{s}} & b) | ({32{!s}} & d);
        y = p + q;
    end
endmodule
